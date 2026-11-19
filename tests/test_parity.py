"""Checks the Python engine against frames recorded from bloub's engine.

    python3 tests/test_parity.py        (or: python3 -m pytest tests)

The fixtures were recorded once from bloub's TypeScript engine (same scenarios,
same timestamps) and are kept as plain JSON, so this test needs nothing but Python.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from baymax.engine import BotEngine  # noqa: E402
from baymax.expressions import expression  # noqa: E402
from baymax.skins import shape_radii  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures" / "bloub_frames.json"
TOL = 0.02  # bloub rounds its output to 2 decimals


def nums(s):
    return [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?(?:e-?\d+)?", s)]


def body_points(path):
    """Endpoints of bloub's Catmull-Rom path = the 64 profile points (shifted by one)."""
    segs = path.rstrip("Z").split("C")
    first = nums(segs[0])
    ends = [nums(s)[4:6] for s in segs[1:]]
    return [tuple(first)] + [tuple(e) for e in ends[:-1]]


def close(a, b, what):
    assert abs(a - b) <= TOL, f"{what}: python {a:.4f} vs bloub {b:.4f}"


def replay(scenario):
    engine = BotEngine()
    ops = list(scenario["ops"])
    for sample in scenario["samples"]:
        t = sample["t"]
        while ops and ops[0][2] <= t:
            kind, name, at = ops.pop(0)
            if kind == "state":
                engine.set_state(name, at)
            elif kind == "expression":
                engine.set_expression(expression(name), at)
            elif kind == "shape":
                engine.set_shape(shape_radii(name), at)
        yield t, engine.sample(t), sample["frame"]


def check(scenario):
    for t, mine, ref in replay(scenario):
        where = f"{scenario['name']} t={t}"
        ref_pts = body_points(ref["bodyPath"])
        assert len(ref_pts) == len(mine.body), where
        for (x, y), (rx, ry) in zip(mine.body, ref_pts):
            close(x, rx, f"{where} body x")
            close(y, ry, f"{where} body y")
        close(mine.body_alpha, ref["bodyAlpha"], f"{where} bodyAlpha")
        if scenario["bodyOnly"]:
            continue
        assert len(mine.eyes) == len(ref["eyes"]), f"{where}: eye count"
        for i, (e, re_) in enumerate(zip(mine.eyes, ref["eyes"])):
            for k, (v, rv) in enumerate(zip(e["m"], nums(re_["matrix"]))):
                close(v, rv, f"{where} eye{i} matrix[{k}]")
            hw = -nums(re_["d"])[0]  # capsule path starts at (-w/2, ...)
            close(max(e["w"], 0.01) / 2, hw, f"{where} eye{i} width")
            close(e["alpha"], re_["alpha"], f"{where} eye{i} alpha")
        assert len(mine.dots) == len(ref["dots"]), f"{where}: dot count"
        for d, rd in zip(mine.dots, ref["dots"]):
            for k in ("x", "y", "r", "opacity"):
                close(d[k], rd[k], f"{where} dot {k}")
        for key in ("notif", "notch"):
            a, b = getattr(mine, key), ref[key]
            assert (a is None) == (b is None), f"{where}: {key} presence"
            if a:
                for k in ("x", "y", "r"):
                    close(a[k], b[k], f"{where} {key} {k}")


def test_parity():
    for scenario in json.loads(FIXTURES.read_text()):
        check(scenario)


if __name__ == "__main__":
    scenarios = json.loads(FIXTURES.read_text())
    failed = 0
    for sc in scenarios:
        try:
            check(sc)
            print(f"ok    {sc['name']}")
        except AssertionError as err:
            failed += 1
            print(f"FAIL  {sc['name']}: {err}")
    print(f"{len(scenarios) - failed}/{len(scenarios)} scenarios match bloub")
    sys.exit(1 if failed else 0)
