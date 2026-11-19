"""Eyes on a sphere, blinking and idle drift. Port of bloub's src/bot/face.ts."""
import bisect
import math

from .mathutil import clamp, create_rng, loop_noise

EYE_SPLIT = 15.46  # half the angle between the eyes on the sphere, degrees
EYE_W = 0.186  # resting eye size, in ball radii
EYE_H = 0.412
REST_GAZE = {"yaw": 28.49, "pitch": 28.62, "roll": -13}


def _deg(d):
    return d * math.pi / 180


def _spin(u, v, angle):
    """Rotate two orthonormal vectors within their shared plane."""
    c, s = math.cos(angle), math.sin(angle)
    return (
        [u[i] * c + v[i] * s for i in range(3)],
        [v[i] * c - u[i] * s for i in range(3)],
    )


def eye_poses(gaze, scale, split=EYE_SPLIT):
    """Position and 2x2 tangent matrix of both eyes. Screen frame: x right, y down."""
    f, right, down = [0, 0, 1], [1, 0, 0], [0, 1, 0]
    f, right = _spin(f, right, _deg(gaze["yaw"]))
    down, f = _spin(down, f, _deg(gaze["pitch"]))
    right, down = _spin(right, down, _deg(gaze["roll"]))

    def build(side):
        ef, er = _spin(f, right, _deg(split * side))
        return {
            "x": ef[0] * scale,
            "y": ef[1] * scale,
            "a": er[0],
            "b": er[1],
            "c": down[0],
            "d": down[1],
            "depth": ef[2],
        }

    return build(-1), build(1)


def _make_blinks():
    """Pre-drawn blink schedule: deterministic, 1.9-4.6 s apart, sometimes double."""
    rng = create_rng(0x5EED)
    out, t = [], 1.4
    while t < 900:
        out.append(t)
        t += 1.9 + rng() * 2.7
        if rng() < 0.18:
            out.append(t)
            t += 0.24
    return out


BLINKS = _make_blinks()
BLINK_DUR = 0.18
BLINK_PERIOD = 900.0  # the schedule covers 900 s; repeat it so the bot never stops blinking


def blink_lid(t):
    t = t % BLINK_PERIOD
    i = bisect.bisect_right(BLINKS, t) - 1
    if i < 0:
        return 1.0
    k = (t - BLINKS[i]) / BLINK_DUR
    if 0 <= k <= 1:
        # fast close, slightly slower reopen
        return 1 - k / 0.45 if k < 0.45 else (k - 0.45) / 0.55
    return 1.0


def liveliness(t, wander=1.0, blink=True, float_=True):
    """Offsets added to the current pose: gaze drift, blinks, a tiny breath."""
    return {
        "dyaw": (loop_noise(t, 11.3, 0.4) * 5.5 + loop_noise(t, 3.7, 2.1) * 1.6) * wander,
        "dpitch": (loop_noise(t, 9.1, 1.3) * 4.2 + loop_noise(t, 4.3, 0.7) * 1.3) * wander,
        "droll": loop_noise(t, 13.7, 3.2) * 2.2 * wander,
        "lid": blink_lid(t) if blink else 1.0,
        "driftx": loop_noise(t, 7.9, 1.9) * 0.006 if float_ else 0.0,
        "drifty": loop_noise(t, 5.3, 0.3) * 0.007 if float_ else 0.0,
        "breath": 1 + math.sin(t / 3.4 * math.pi * 2) * 0.005 if float_ else 1.0,
    }


def blink_scale(lid):
    """A blink is a vertical squash in screen space, down to 6 %."""
    return 0.06 + 0.94 * clamp(lid)
