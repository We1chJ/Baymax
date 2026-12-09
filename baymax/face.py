"""The Baymax face, all in one file.

A Python port of the bloub avatar engine (github.com/jeremy-prt/bloub, MIT,
see LICENSE-bloub). Read it top to bottom:

    Face         the one class the rest of the code uses (just below)
    Maths        easing curves, loop noise, deterministic random
    Profiles     measured egg/hexagon/triangle outlines
    Shapes       bodies as 64 radii, morphing, eye capsules
    Eyes         eyes on a sphere, blink schedule, idle drift
    Choices      the 8 shapes, 12 colours and 16 expressions
    States       idle, wink, wide... as poses over time
    Engine       sample(t): the whole face at time t, as numbers
    Drawing      numbers -> a Pillow picture (eyes are holes in the body)

Usage:
    face = Face(size=(480, 320), shape="pebble", color="ink", expression="shy")
    face.set_state("wink", now)
    image = face.frame(now)          # a PIL image, ready for any screen
"""
import bisect
import math
from dataclasses import dataclass, field, replace
from typing import Callable

from PIL import Image, ImageChops, ImageDraw


# ============================================================================
# Face  (the public API: everything else in this file serves this class)
# ============================================================================


class Face:
    """One animated face. Every setter takes `now` (seconds since start) so the
    motion stays a pure function of time: frame(now) never changes state."""

    def __init__(self, size=(480, 320), state="idle", shape="circle", color="ink", expression=None,
                 paper="#f9f9f9", view=120.0, breathe=False):
        if state not in STATE_BY_ID:
            raise ValueError(f"unknown state {state!r}; choose from {', '.join(STATE_BY_ID)}")
        self.engine = BotEngine(initial=state, breathe=breathe)
        self.renderer = Renderer(size=size, color=color_hex(color), paper=color_hex(paper), view=view)
        self.color_name = color
        self.shape_name = "circle"  # the states' own body until another shape is chosen
        if shape != "circle":
            self.set_shape(shape, 0.0)
        self.expression_name = None
        self.set_expression(expression, 0.0)

    @property
    def state(self):
        return self.engine.state

    def set_state(self, name, now):
        self.engine.set_state(name, now)

    def set_shape(self, name, now):
        self.engine.set_shape(shape_radii(name), now)
        self.shape_name = name

    def set_expression(self, name, now):
        """name=None (or "none") keeps each state's own face."""
        name = None if name in (None, "none") else name
        self.engine.set_expression(None if name is None else expression(name), now)
        self.expression_name = name

    def set_color(self, name):
        self.renderer.color = color_hex(name)
        self.color_name = name

    def set_paper(self, color):
        self.renderer.paper = color_hex(color)

    def frame(self, now):
        """The picture at time `now`."""
        return self.renderer.draw(self.engine.sample(now))


# ============================================================================
# Maths  (from mathutil.py)
# Small maths helpers. Port of bloub's src/bot/math.ts.
# ============================================================================

TAU = math.pi * 2


def clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


def lerp(a, b, t):
    return a + (b - a) * t


# Transitions are exponential ease-outs (measured off the reference video).
def ease_out_cubic(t):
    return 1 - (1 - t) ** 3


def ease_in_out_cubic(t):
    return 4 * t**3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def ease_out_quint(t):
    return 1 - (1 - t) ** 5


def loop_noise(t, period, seed=0.0):
    """Smooth periodic noise, used for the slow gaze drift."""
    p = t / period * TAU
    return (
        0.55 * math.sin(p + seed)
        + 0.3 * math.sin(2 * p + seed * 1.7 + 1.1)
        + 0.15 * math.sin(3 * p + seed * 2.3 + 2.4)
    )


_M32 = 0xFFFFFFFF


def _imul(a, b):
    return (a * b) & _M32


def create_rng(seed):
    """Deterministic PRNG (mulberry32), bit-for-bit the same as the JS version."""
    a = seed & _M32

    def rng():
        nonlocal a
        a = (a + 0x6D2B79F5) & _M32
        t = _imul(a ^ (a >> 15), 1 | a)
        t = ((t + _imul(t ^ (t >> 7), 61 | t)) & _M32) ^ t
        return ((t ^ (t >> 14)) & _M32) / 4294967296

    return rng


# ============================================================================
# Measured profiles  (from profiles.py)
# Measured radial profiles (r(theta), ball radius = 1).
#
# Copied from bloub's src/bot/profiles.ts, which is generated from the
# reference video. theta = 0 points right and grows clockwise (y points down).
# ============================================================================

PROFILE_SAMPLES = 64

PROFILES = {
    "egg": [
        0.8369, 0.8424, 0.8497, 0.8585, 0.8674, 0.8775, 0.8878, 0.8983,
        0.9089, 0.9185, 0.9288, 0.9374, 0.9445, 0.9504, 0.9543, 0.9559,
        0.9555, 0.9519, 0.9466, 0.9389, 0.9302, 0.9193, 0.9085, 0.8969,
        0.8852, 0.8734, 0.8625, 0.8513, 0.8411, 0.8325, 0.8243, 0.8179,
        0.8137, 0.8112, 0.8102, 0.8128, 0.8178, 0.8262, 0.8374, 0.8518,
        0.8702, 0.8922, 0.9169, 0.9446, 0.9741, 1.0023, 1.0267, 1.0433,
        1.0481, 1.0393, 1.0216, 0.9970, 0.9697, 0.9418, 0.9169, 0.8949,
        0.8760, 0.8604, 0.8490, 0.8394, 0.8337, 0.8314, 0.8305, 0.8326,
    ],
    "hexagon": [
        0.9210, 0.9282, 0.9441, 0.9706, 0.9984, 1.0059, 0.9896, 0.9562,
        0.9290, 0.9124, 0.9047, 0.9058, 0.9157, 0.9349, 0.9642, 0.9873,
        0.9882, 0.9665, 0.9336, 0.9105, 0.8968, 0.8918, 0.8955, 0.9080,
        0.9293, 0.9611, 0.9820, 0.9812, 0.9590, 0.9282, 0.9089, 0.8978,
        0.8964, 0.9026, 0.9189, 0.9439, 0.9778, 0.9990, 0.9964, 0.9713,
        0.9439, 0.9274, 0.9196, 0.9206, 0.9308, 0.9502, 0.9799, 1.0121,
        1.0226, 1.0071, 0.9752, 0.9510, 0.9366, 0.9316, 0.9351, 0.9485,
        0.9711, 1.0026, 1.0213, 1.0155, 0.9863, 0.9547, 0.9347, 0.9232,
    ],
    "triangle": [
        0.7819, 0.8211, 0.8747, 0.9440, 1.0223, 1.0960, 1.1401, 1.1340,
        1.0808, 1.0047, 0.9265, 0.8603, 0.8104, 0.7730, 0.7450, 0.7273,
        0.7151, 0.7118, 0.7148, 0.7245, 0.7427, 0.7680, 0.8037, 0.8518,
        0.9148, 0.9876, 1.0583, 1.1073, 1.1109, 1.0667, 0.9940, 0.9164,
        0.8482, 0.7948, 0.7555, 0.7261, 0.7056, 0.6925, 0.6859, 0.6869,
        0.6938, 0.7084, 0.7305, 0.7615, 0.8040, 0.8595, 0.9311, 1.0092,
        1.0791, 1.1171, 1.1054, 1.0501, 0.9779, 0.9050, 0.8450, 0.7990,
        0.7656, 0.7413, 0.7258, 0.7160, 0.7146, 0.7204, 0.7330, 0.7528,
    ],
}


# ============================================================================
# Shapes  (from shape.py)
# Body silhouettes as radial profiles. Port of bloub's src/bot/shape.ts.
#
# Every shape is 64 radii sampled at the same angles, so morphing between two
# shapes is just a linear blend of the radii.
# ============================================================================

ANGLES = [i / PROFILE_SAMPLES * TAU for i in range(PROFILE_SAMPLES)]
COS = [math.cos(a) for a in ANGLES]
SIN = [math.sin(a) for a in ANGLES]


@dataclass
class Silhouette:
    radii: list
    rot: float = 0.0  # radians
    cx: float = 0.0  # centre offset, in ball radii
    cy: float = 0.0
    sx: float = 1.0  # squash and stretch, applied after rotation
    sy: float = 1.0


def circle(radius, **pose):
    return Silhouette([radius] * PROFILE_SAMPLES, **pose)


def silhouette(name, **pose):
    return Silhouette(list(PROFILES[name]), **pose)


def blend(a, b, t):
    d_rot = b.rot - a.rot
    while d_rot > math.pi:  # shortest way round
        d_rot -= TAU
    while d_rot < -math.pi:
        d_rot += TAU
    return Silhouette(
        [lerp(ra, rb, t) for ra, rb in zip(a.radii, b.radii)],
        a.rot + d_rot * t,
        lerp(a.cx, b.cx, t),
        lerp(a.cy, b.cy, t),
        lerp(a.sx, b.sx, t),
        lerp(a.sy, b.sy, t),
    )


def to_points(s, scale):
    """Silhouette -> 64 screen points (viewBox units)."""
    cr, sr = math.cos(s.rot), math.sin(s.rot)
    pts = []
    for i in range(PROFILE_SAMPLES):
        x, y = s.radii[i] * COS[i], s.radii[i] * SIN[i]
        rx, ry = x * cr - y * sr, x * sr + y * cr
        pts.append(((rx * s.sx + s.cx) * scale, (ry * s.sy + s.cy) * scale))
    return pts


def smooth_closed(pts, tension=1 / 6, steps=4):
    """Closed polyline -> Catmull-Rom curve, sampled back into a denser polygon."""
    n = len(pts)
    out = []
    for i in range(n):
        p0, p1, p2, p3 = pts[(i - 1) % n], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        c1 = (p1[0] + (p2[0] - p0[0]) * tension, p1[1] + (p2[1] - p0[1]) * tension)
        c2 = (p2[0] - (p3[0] - p1[0]) * tension, p2[1] - (p3[1] - p1[1]) * tension)
        for k in range(steps):
            t = k / steps
            u = 1 - t
            out.append((
                u**3 * p1[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t**3 * p2[0],
                u**3 * p1[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t**3 * p2[1],
            ))
    return out


def radius_at_angle(radii, angle):
    n = len(radii)
    t = ((angle / TAU) % 1) * n
    i = math.floor(t)
    return lerp(radii[i % n], radii[(i + 1) % n], t - i)


def profile_from_polygon(poly, cx, cy):
    """Any polygon -> radial profile, by casting rays from (cx, cy)."""
    radii = []
    n = len(poly)
    for k in range(PROFILE_SAMPLES):
        dx, dy = COS[k], SIN[k]
        best = 0.0
        for i in range(n):
            a, b = poly[i], poly[(i + 1) % n]
            ex, ey = b[0] - a[0], b[1] - a[1]
            den = dx * ey - dy * ex
            if abs(den) < 1e-9:
                continue
            px, py = a[0] - cx, a[1] - cy
            t = (px * ey - py * ex) / den
            u = (px * dy - py * dx) / den
            if t > best and 0 <= u <= 1:
                best = t
        radii.append(best)
    return radii


def hull_of_circles(x1, y1, r1, x2, y2, r2, steps=96):
    """Convex hull of two circles, as a polygon."""
    dx, dy = x2 - x1, y2 - y1
    dist = math.hypot(dx, dy) or 1e-6
    base = math.atan2(dy, dx)
    spread = math.acos(max(-1, min(1, (r1 - r2) / dist)))
    pts = []
    half = steps // 2
    for i in range(half + 1):
        a = base + spread + (TAU - 2 * spread) * i / half
        pts.append((x1 + math.cos(a) * r1, y1 + math.sin(a) * r1))
    for i in range(half + 1):
        a = base - spread + (2 * spread) * i / half
        pts.append((x2 + math.cos(a) * r2, y2 + math.sin(a) * r2))
    return pts


def superellipse_profile(n, sx=1.0, sy=1.0):
    return [
        (abs(COS[i] / sx) ** n + abs(SIN[i] / sy) ** n) ** (-1 / n)
        for i in range(PROFILE_SAMPLES)
    ]


def union_of_circles_profile(circles):
    out = []
    for i in range(PROFILE_SAMPLES):
        dx, dy = COS[i], SIN[i]
        best = 0.0
        for x, y, r in circles:
            b = dx * x + dy * y
            disc = b * b - (x * x + y * y - r * r)
            if disc >= 0:
                best = max(best, b + math.sqrt(disc))
        out.append(best)
    return out


def _rounded_polygon(verts, rc, arc_steps=10):
    n = len(verts)

    def normal(a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy) or 1
        return math.atan2(-dx / length, dy / length)

    out = []
    for i in range(n):
        prev, cur, nxt = verts[(i - 1) % n], verts[i], verts[(i + 1) % n]
        a0, a1 = normal(prev, cur), normal(cur, nxt)
        d = a1 - a0
        while d > math.pi:
            d -= TAU
        while d < -math.pi:
            d += TAU
        for k in range(arc_steps + 1):
            a = a0 + d * k / arc_steps
            out.append((cur[0] + math.cos(a) * rc, cur[1] + math.sin(a) * rc))
    return out


def regular_polygon_profile(sides, radius, rc, rotation_deg=0.0):
    rot = math.radians(rotation_deg)
    verts = [
        (math.cos(rot + i / sides * TAU) * (radius - rc), math.sin(rot + i / sides * TAU) * (radius - rc))
        for i in range(sides)
    ]
    return profile_from_polygon(_rounded_polygon(verts, rc), 0, 0)


def capsule_points(w, h, steps=10):
    """Stadium (the exact eye shape) centred on the origin, as a polygon."""
    hw, hh = max(w, 0.01) / 2, max(h, 0.01) / 2
    r = min(hw, hh)
    corners = [
        (-hw + r, -hh + r, math.pi),  # top-left, from left to top
        (hw - r, -hh + r, 1.5 * math.pi),  # top-right
        (hw - r, hh - r, 0.0),  # bottom-right
        (-hw + r, hh - r, 0.5 * math.pi),  # bottom-left
    ]
    pts = []
    for cx, cy, start in corners:
        for k in range(steps + 1):
            a = start + (math.pi / 2) * k / steps
            pts.append((cx + math.cos(a) * r, cy + math.sin(a) * r))
    return pts


# ============================================================================
# Eyes, blinks and idle drift  (from face.py)
# Eyes on a sphere, blinking and idle drift. Port of bloub's src/bot/face.ts.
# ============================================================================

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


# ============================================================================
# Shapes and colours you can pick  (from skins.py)
# Customiser shapes and colours. Port of bloub's src/bot/skins.ts.
#
# Names accept the English labels from the Grok Bots Studio (pebble, ink...) as
# well as bloub's French ids (galet, encre...).
# ============================================================================

def _normalize(radii, peak_to=1.0):
    peak = max(radii)
    return [r * peak_to / peak for r in radii] if peak > 0 else radii


_pebble = _normalize(
    [1 + 0.075 * math.cos(2 * a + 0.5) + 0.035 * math.cos(3 * a + 2.1) for a in ANGLES], 1.02
)
_cloud = _normalize(
    union_of_circles_profile([
        (-0.44, 0.2, 0.54),
        (0.46, 0.2, 0.5),
        (0.02, 0.3, 0.6),
        (-0.24, -0.3, 0.48),
        (0.3, -0.24, 0.44),
    ]),
    1.02,
)
_droplet = _normalize(profile_from_polygon(hull_of_circles(0, 0.28, 0.66, 0, -0.96, 0.05), 0, 0), 1.04)
_capsule = profile_from_polygon(hull_of_circles(-0.42, 0, 0.62, 0.42, 0, 0.62), 0, 0)

SHAPES = {
    "circle": [1.0] * PROFILE_SAMPLES,
    "pebble": _pebble,
    "squircle": _normalize(superellipse_profile(4.2), 1.15),
    "capsule": _capsule,
    "triangle": regular_polygon_profile(3, 1.12, 0.34, -90),
    "hexagon": regular_polygon_profile(6, 1.04, 0.26, 0),
    "cloud": _cloud,
    "droplet": _droplet,
}

COLORS = {
    "ink": "#0a0a0c",
    "brown": "#8b5e3c",
    "red": "#e8483f",
    "orange": "#f08a24",
    "amber": "#f0b429",
    "green": "#3ecf8e",
    "turquoise": "#2fbfa0",
    "blue": "#3b93f0",
    "purple": "#8b5cf6",
    "pink": "#e152b0",
    "grey": "#a3a3a3",
    "cream": "#f1efe9",
}

# bloub's French ids -> English names
_SHAPE_COLOR_ALIASES = {
    "cercle": "circle", "galet": "pebble", "hexagone": "hexagon", "nuage": "cloud", "goutte": "droplet",
    "encre": "ink", "brun": "brown", "rouge": "red", "ambre": "amber", "vert": "green", "bleu": "blue",
    "violet": "purple", "rose": "pink", "gris": "grey", "gray": "grey", "creme": "cream",
}


def shape_radii(name):
    name = _SHAPE_COLOR_ALIASES.get(name, name)
    if name not in SHAPES:
        raise ValueError(f"unknown shape {name!r}; choose from {', '.join(SHAPES)}")
    return SHAPES[name]


def color_hex(name):
    """A colour name, or any '#rrggbb' value."""
    if name.startswith("#"):
        return name
    name = _SHAPE_COLOR_ALIASES.get(name, name)
    if name not in COLORS:
        raise ValueError(f"unknown colour {name!r}; choose from {', '.join(COLORS)} or #rrggbb")
    return COLORS[name]


# ============================================================================
# Expressions you can pick  (from expressions.py)
# Resting expressions (the Studio's "face"). Port of bloub's src/bot/expressions.ts.
#
# An expression is a head orientation, an eye spacing, and the size/tilt of each eye.
# It only applies to the idle state, like in bloub.
# ============================================================================

def eye(w, h, tilt=0.0, open_=1.0):
    return {"w": w, "h": h, "tilt": tilt, "open": open_}


def pair(w, h, tilt=0.0, open_=1.0):
    """Both eyes the same, with mirrored tilts."""
    return [eye(w, h, tilt, open_), eye(w, h, -tilt, open_)]


def _gaze(yaw, pitch, roll):
    return {"yaw": yaw, "pitch": pitch, "roll": roll}


# English names match the Grok Bots Studio; bloub's French id is in the comment.
EXPRESSIONS = {
    "neutral": (dict(REST_GAZE), EYE_SPLIT, [eye(EYE_W, EYE_H), eye(EYE_W, EYE_H)]),  # neutre
    "attentive": (_gaze(4, 5, -4), 16, pair(0.21, 0.44)),  # attentif
    "surprised": (_gaze(3, -3, 0), 19, pair(0.45, 0.47)),  # surpris
    "excited": (_gaze(6, -14, 0), 19.5, pair(0.4, 0.56, -10)),  # excite
    "happy": (_gaze(5, 9, 0), 17, pair(0.27, 0.17, 14)),  # heureux
    "laughing": (_gaze(4, 14, 0), 18, pair(0.34, 0.13, 20)),  # hilare
    "angry": (_gaze(3, 7, 0), 17, pair(0.34, 0.15, 30)),  # colere
    "sad": (_gaze(3, -13, 0), 16, pair(0.22, 0.4, -28)),  # triste
    "scared": (_gaze(2, -20, 0), 20.5, pair(0.4, 0.6)),  # effraye
    "suspicious": (_gaze(12, 6, -6), 16, [eye(0.21, 0.4), eye(0.22, 0.15)]),  # mefiant
    "confused": (_gaze(-14, 3, 8), 16.5, [eye(0.2, 0.44, -18), eye(0.28, 0.17, 14)]),  # confus
    "curious": (_gaze(16, -9, -15), 16.5, [eye(0.24, 0.46, -8), eye(0.2, 0.38, -8)]),  # curieux
    "proud": (_gaze(5, 17, 0), 17, pair(0.3, 0.15, 18)),  # fier
    "shy": (_gaze(-19, -14, -7), 14, pair(0.17, 0.3)),  # timide
    "unimpressed": (_gaze(-22, 2, 0), 16, pair(0.3, 0.12)),  # blase
    "sleepy": (_gaze(6, -9, -3), 16, pair(0.2, 0.42, 0, 0.42)),  # somnolent
}

_EXPRESSION_ALIASES = {
    "neutre": "neutral", "attentif": "attentive", "surpris": "surprised", "excite": "excited",
    "heureux": "happy", "hilare": "laughing", "colere": "angry", "triste": "sad", "effraye": "scared",
    "mefiant": "suspicious", "confus": "confused", "curieux": "curious", "fier": "proud",
    "timide": "shy", "blase": "unimpressed", "somnolent": "sleepy",
}


def expression(name):
    """Expression by name -> {'id', 'gaze', 'split', 'eyes'} (fresh copy)."""
    name = _EXPRESSION_ALIASES.get(name, name)
    if name not in EXPRESSIONS:
        raise ValueError(f"unknown expression {name!r}; choose from {', '.join(EXPRESSIONS)}")
    gaze, split, eyes = EXPRESSIONS[name]
    return {"id": name, "gaze": dict(gaze), "split": split, "eyes": [dict(e) for e in eyes]}


def lerp_eye(a, b, t):
    return {k: lerp(a.get(k, 0.0), b.get(k, 0.0), t) for k in ("w", "h", "tilt", "open")}


def blend_expression(a, b, t):
    return {
        "id": b["id"],
        "gaze": {k: lerp(a["gaze"][k], b["gaze"][k], t) for k in ("yaw", "pitch", "roll")},
        "split": lerp(a["split"], b["split"], t),
        "eyes": [lerp_eye(a["eyes"][0], b["eyes"][0], t), lerp_eye(a["eyes"][1], b["eyes"][1], t)],
    }


# ============================================================================
# Animated states  (from states.py)
# Animated states. Port of the drawable subset of bloub's src/bot/states.ts.
#
# All of bloub's states: idle, thinking, wink, wide, alert, notify, exclaim,
# sleep, egg, hexagon, play, orbit, burst, comet, plus swirl (a short ring
# flourish that keeps the chosen shape and face; not in SEQUENCE).
# ============================================================================

# decor.ts constants
DOT_X = (-0.557, -0.013, 0.532)
DOT_R = 0.165
DOT_PEAK = 1.25
NOTIF_BLUE = "#2496e8"
NOTIF_ANGLE = -42
NOTIF_DIST = 1.003
NOTIF_R = 0.15
NOTIF_POP = 1.14
NOTIF_MARGIN = 0.054


def wheel(hue, s=0.55, l=0.62):
    """HSL hue (degrees) -> (r, g, b), bloub's pastel colour wheel."""
    h = hue % 360
    c = (1 - abs(2 * l - 1)) * s
    x = c * (1 - abs((h / 60) % 2 - 1))
    m = l - c / 2
    rgb = [(c, x, 0), (x, c, 0), (0, c, x), (0, x, c), (x, 0, c), (c, 0, x)][min(5, int(h // 60))]
    return tuple(round((v + m) * 255) for v in rgb)


def arc_render(seed, t, scale, opacity=1.0):
    """A ribbon: part of a tilted 3D ellipse, spinning. Points with z < 0 are
    behind the body ('back'), the rest in front. Coloured along a gradient."""
    spin = seed["phase"] + t * seed["speed"] * TAU
    cu, su = math.cos(seed["tilt"]), math.sin(seed["tilt"])
    a, k = seed["a"], seed["k"]
    kz = math.sqrt(max(0.0, 1 - k * k))
    n, span = 64, seed["sweep"] * TAU
    front, back, prev = [], [], None
    for i in range(n + 1):
        th = spin + i / n * span
        ct, st = math.cos(th), math.sin(th)
        x = a * (ct * cu - st * su * k) + seed["cx"]
        y = a * (ct * su + st * cu * k) + seed["cy"]
        behind = a * st * kz < 0
        side = back if behind else front
        if behind != prev:
            side.append([])
        side[-1].append((x * scale, y * scale))
        prev = behind
    gx, gy = cu * a * scale, su * a * scale
    cx, cy = seed["cx"] * scale, seed["cy"] * scale
    hue, hue_span = seed["hue"], seed["hue_span"]
    return {
        "front": front,
        "back": back,
        "width": seed["width"] * scale,
        "opacity": opacity,
        "grad": ((cx - gx, cy - gy), (cx + gx, cy + gy)),
        "stops": [wheel(hue), wheel(hue + hue_span * 0.5), wheel(hue + hue_span)],
    }


def _arc_seed(a, k, tilt, speed, phase, sweep, hue, hue_span, width, cx=0.0, cy=0.0):
    return dict(a=a, k=k, tilt=tilt, speed=speed, phase=phase, sweep=sweep, hue=hue,
                hue_span=hue_span, width=width, cx=cx, cy=cy)


def _rings():
    r = create_rng(0xA11CE)  # call order matters: same numbers as bloub
    return [_arc_seed(a=1.3 + r() * 0.1, k=0.05 + r() * 0.4, tilt=i / 6 * math.pi + r() * 0.5,
                      speed=3 + r() * 0.7, phase=r() * TAU, sweep=0.6 + r() * 0.25,
                      hue=i * 60 + r() * 30, hue_span=60 + r() * 60, width=0.05 + r() * 0.012, cy=0.1)
            for i in range(6)]


RINGS = _rings()

SWOOSH = [_arc_seed(a=0.78 + i * 0.2, k=0.05 + i * 0.02, tilt=-0.62 + i * 0.05, speed=0.3, phase=0.06 * i,
                    sweep=0.4, hue=95 + i * 62, hue_span=100, width=0.05, cy=-0.12)
          for i in range(4)]


def _comet_ribbons():
    r = create_rng(0xC0E7)
    out = []
    for i in range(4):
        d = i - 1.5
        out.append(_arc_seed(a=0.85 * (1 + d * 0.03), k=(0.15 / 0.85) * (1 + d * 0.16),
                             tilt=math.radians(34) + d * 0.035, speed=210 / 360,
                             phase=-i * 0.045 + r() * 0.012, sweep=0.34, hue=i * 85 + r() * 20,
                             hue_span=80, width=0.095))
    return out


COMET_RIBBONS = _comet_ribbons()
COMET_DOT = 0.129


def _particle_seeds():
    r = create_rng(0xBEEF)
    return [{"birth": i * 0.2, "angle": r() * TAU, "rho": 0.58 + r() * 0.18} for i in range(5)]


PARTICLES = _particle_seeds()


def particles(t):
    """Burst debris: five specks spiral into the shrunken body (ball radii)."""
    out = []
    for p in PARTICLES:
        u = t - p["birth"]
        if u < 0 or u > 0.62:
            continue
        rho = p["rho"] * 0.75 ** (u * 10)
        a = p["angle"] + math.radians(u * 100)
        out.append({"x": math.cos(a) * rho, "y": math.sin(a) * rho, "r": 0.04 + 0.028 * clamp(u / 0.55),
                    "opacity": clamp(u / 0.06) * clamp((0.62 - u) / 0.08)})
    return out


@dataclass
class Pose:
    sil: Silhouette = field(default_factory=lambda: circle(1))
    offx: float = 0.0
    offy: float = 0.0
    gaze: dict = field(default_factory=lambda: dict(REST_GAZE))
    split: float = EYE_SPLIT
    eyes: list = field(default_factory=lambda: pair(EYE_W, EYE_H))
    eye_alpha: float = 1.0
    body_alpha: float = 1.0
    dots: list = field(default_factory=list)  # {'x', 'y', 'r', 'opacity'[, 'poly', 'rot']} in ball radii
    notif: dict = None  # {'x', 'y', 'r', 'notch'}
    arcs: list = field(default_factory=list)  # {'seed', 't', 'opacity'}: coloured 3D ribbons
    dots_behind: bool = False  # True: dots pass behind the body (burst particles)


@dataclass
class StateDef:
    id: str
    duration: float  # how long it holds when cycling
    morph: float  # length of the fade into this state
    blink_in: bool  # hide the entrance behind a blink
    base_body: bool  # the chosen shape replaces the body
    base_face: bool  # the chosen expression replaces the face
    pose: Callable[[float], Pose]


def _dot_pulse(t, index):
    p = ((t - index * 0.5) / 1.5) % 1
    k = 0.5 - 0.5 * math.cos(p * TAU) if p < 0.5 else 0.0
    return clamp(k * 2)


def _thinking(t):
    mid = _dot_pulse(t, 1)
    emerge = 0.3 + 0.7 * ease_out_cubic(clamp(t / 0.3))
    dots = []
    for i in (0, 2):
        k = _dot_pulse(t, i)
        dots.append({"x": DOT_X[i] * emerge, "y": 0.0, "r": DOT_R * (1 + (DOT_PEAK - 1) * k),
                     "opacity": 0.55 + 0.45 * k})
    # the ball itself becomes the middle dot
    return Pose(sil=circle(DOT_R * (1 + (DOT_PEAK - 1) * mid), cx=DOT_X[1]), eye_alpha=0.0, dots=dots)


def _notify(t):
    p = clamp(t / 0.45)
    pop = 1 + (NOTIF_POP - 1) * math.sin(p * math.pi) * (1 - p * 0.35)
    r = NOTIF_R * (pop if p < 1 else 1)
    a = math.radians(NOTIF_ANGLE)
    return Pose(
        gaze=_gaze(-21.94, -5.82, -12.2),
        split=18.89,
        eyes=pair(0.505, 0.498),
        notif={"x": math.cos(a) * NOTIF_DIST, "y": math.sin(a) * NOTIF_DIST, "r": r, "notch": r + NOTIF_MARGIN},
    )


# The upright "!" bar: convex hull of two circles (tapered).
_BAR_CY = -0.1875
_BAR_UPRIGHT = profile_from_polygon(hull_of_circles(0, -0.505, 0.132, 0, 0.13, 0.075), 0, _BAR_CY)
# The leaning "!" of alert: a plain capsule, and its dot is a teardrop.
_BAR_ITALIC = profile_from_polygon(hull_of_circles(0, -0.2535, 0.1345, 0, 0.2535, 0.1345), 0, 0)
_TEAR = hull_of_circles(0, 0, 0.118, 0, 0.172, 0.012)
_TRI_ORBIT = 0.213  # the triangle tumbles: its centre circles the origin


def _spinning_triangle(rot):
    return silhouette("triangle", rot=rot, cx=-_TRI_ORBIT * math.sin(rot), cy=_TRI_ORBIT * math.cos(rot))


def _alert(t):
    travel = ease_in_out_cubic(clamp(t / 1.5)) * 0.82 - 0.087  # slides right
    back = clamp((t - 1.6) / 0.4) if t > 1.6 else 0.0
    x = travel * (1 - back) + 0.1 * back
    buzz = math.sin(t * 2.5 * TAU) * 0.005  # bar and dot buzz in opposite phase
    tilt = math.radians(17.7)
    return Pose(
        sil=Silhouette(list(_BAR_ITALIC), rot=tilt, cx=x, cy=-0.325 - buzz),
        eye_alpha=0.0,
        dots=[{"x": x - math.sin(tilt) * 0.58, "y": -0.325 + math.cos(tilt) * 0.58 + buzz * 2.8,
               "r": 0.118, "poly": _TEAR, "rot": tilt, "opacity": 1.0}],
    )


def _play(t):
    fade = clamp(t / 0.35) * clamp((2.2 - t) / 0.5)
    return Pose(
        sil=_spinning_triangle(0.0), gaze=_gaze(12, -8, -6), split=15, eyes=pair(0.18, 0.34),
        # the swoosh sweeps right to left across the triangle
        arcs=[{"seed": {**s, "cx": 0.45 - t * 0.42}, "t": t, "opacity": fade} for s in SWOOSH],
    )


def _orbit(t):
    ramp = ease_in_out_cubic(clamp(t / 0.35))
    rot = -TAU * 1.25 * t * ramp
    back = ease_in_out_cubic(clamp((t - 1.6) / 0.9))  # triangle relaxes into the ball
    tri = _spinning_triangle(rot)
    fade = clamp(t / 0.8) * clamp((3.6 - t) / 0.9)
    return Pose(
        sil=Silhouette([r + (1 - r) * back for r in tri.radii], rot=rot, cx=tri.cx * (1 - back),
                       cy=tri.cy * (1 - back)),
        gaze=_gaze(REST_GAZE["yaw"] + math.sin(t * 6.5) * 65 * (1 - back), -4 + back * 32, -13),
        eyes=pair(0.18, 0.34 + back * 0.07),
        arcs=[{"seed": s, "t": t, "opacity": fade * clamp((t - i * 0.13) / 0.3)} for i, s in enumerate(RINGS)],
    )


def _swirl(t):
    return Pose(arcs=[{"seed": s, "t": t, "opacity": clamp((t - i * 0.06) / 0.14) * clamp((1.22 - t) / 0.34)}
                      for i, s in enumerate(RINGS[:3])])


def _burst(t):
    collapse = 1 - 0.834 * ease_out_quint(clamp(t / 0.7))
    regrow = ease_out_quint(clamp((t - 1.7) / 0.7))
    return Pose(sil=circle(collapse + (1 - collapse) * regrow), eye_alpha=clamp((t - 1.85) / 0.4),
                dots=particles(t), dots_behind=True)


def _comet(t):
    collapse = 1 - (1 - COMET_DOT) * ease_out_quint(clamp(t / 0.55))
    regrow = ease_out_quint(clamp((t - 1.85) / 0.6))
    fade = clamp((t - 0.15) / 0.25) * clamp((1.95 - t) / 0.3)
    return Pose(
        sil=circle(collapse + (1 - collapse) * regrow, cy=math.sin(clamp(t / 1.7) * math.pi) * 0.035),
        eye_alpha=clamp((t - 2) / 0.35),
        arcs=[{"seed": s, "t": t, "opacity": fade} for s in COMET_RIBBONS],
    )


STATES = [
    StateDef("idle", 2.4, 0.45, False, True, True, lambda t: Pose()),
    StateDef("thinking", 2.6, 0.4, True, False, False, _thinking),
    StateDef("wink", 1.6, 0.3, True, True, False, lambda t: Pose(
        gaze=_gaze(-5.37, 4.55, 6.7),
        split=16.25,
        # the closed eye is a wide dash, not the open eye squashed
        eyes=[{"w": 0.236, "h": 0.464, "tilt": 0.0, "open": 1.0},
              {"w": 0.447, "h": 0.089, "tilt": 0.0, "open": 1.0}],
    )),
    StateDef("wide", 1.8, 0.55, True, True, False, lambda t: Pose(
        gaze=_gaze(6.92, -21.96, 11.6), split=18.43, eyes=pair(0.356, 0.875))),
    StateDef("alert", 2.4, 0.45, False, False, False, _alert),
    StateDef("notify", 2.2, 0.5, True, True, False, _notify),
    StateDef("exclaim", 2.0, 0.45, False, False, False, lambda t: Pose(
        sil=Silhouette(list(_BAR_UPRIGHT), cy=_BAR_CY),
        eye_alpha=0.0,
        dots=[{"x": -0.012, "y": 0.526, "r": 0.113, "opacity": 1.0}],
    )),
    StateDef("sleep", 2.4, 0.5, False, False, False, lambda t: Pose(
        # measured bounce: +-0.19 around +0.11, period 0.6 s
        sil=circle(0.1585, cy=0.11 + math.sin(t * (TAU / 0.6)) * 0.19), eye_alpha=0.0)),
    StateDef("egg", 1.8, 0.4, True, False, False, lambda t: Pose(
        sil=silhouette("egg"), gaze=_gaze(19.97, 26.01, -17.1), split=11.07, eyes=pair(0.164, 0.385))),
    StateDef("hexagon", 1.6, 0.4, True, False, False, lambda t: Pose(
        sil=silhouette("hexagon"), gaze=_gaze(23.11, 24.42, -13.3), split=13.37, eyes=pair(0.177, 0.411))),
    StateDef("play", 2.0, 0.5, True, False, False, _play),
    StateDef("orbit", 3.4, 0.6, False, False, False, _orbit),
    StateDef("burst", 2.6, 0.4, False, False, False, _burst),
    StateDef("comet", 2.4, 0.45, False, False, False, _comet),
    StateDef("swirl", 1.3, 0.3, True, True, True, _swirl),
]

STATE_BY_ID = {s.id: s for s in STATES}
SEQUENCE = [s.id for s in STATES if s.id != "swirl"]  # swirl is a UI flourish, not in bloub's sequence


# ============================================================================
# Engine  (from engine.py)
# The bot engine. Port of bloub's src/bot/engine.ts (minus pointer gaze and eyefit).
#
# `sample(now)` is a pure function of time: setters are timestamped, and
# sampling never changes state, so dropping frames never makes the motion slip.
# ============================================================================

RAYON = 100  # ball radius in viewBox units (bloub's repere.ts)


@dataclass
class Frame:
    body: list  # 64 (x, y) points, viewBox units
    body_alpha: float
    eyes: list  # {'w', 'h', 'm': (a, b, c, d, e, f), 'alpha'}; eye = capsule(w, h) under SVG matrix m
    dots: list  # {'x', 'y', 'r', 'opacity'[, 'poly': points]}
    notif: dict  # {'x', 'y', 'r'} or None
    notch: dict  # {'x', 'y', 'r'} or None
    arcs: list = field(default_factory=list)  # arc_render() results, viewBox units
    dots_behind: bool = False


def _blend_pose(a, b, t):
    out = 1 - t
    return Pose(
        sil=blend(a.sil, b.sil, t),
        offx=lerp(a.offx, b.offx, t),
        offy=lerp(a.offy, b.offy, t),
        gaze={k: lerp(a.gaze[k], b.gaze[k], t) for k in ("yaw", "pitch", "roll")},
        split=lerp(a.split, b.split, t),
        eyes=[lerp_eye(a.eyes[0], b.eyes[0], t), lerp_eye(a.eyes[1], b.eyes[1], t)],
        eye_alpha=lerp(a.eye_alpha, b.eye_alpha, t),
        body_alpha=lerp(a.body_alpha, b.body_alpha, t),
        dots=[{**d, "opacity": d["opacity"] * out} for d in a.dots]
        + [{**d, "opacity": d["opacity"] * t} for d in b.dots],
        notif=a.notif if t < 0.5 else b.notif,
        arcs=[{**r, "opacity": r["opacity"] * out} for r in a.arcs]
        + [{**r, "opacity": r["opacity"] * t} for r in b.arcs],
        dots_behind=a.dots_behind if t < 0.5 else b.dots_behind,
    )


class BotEngine:
    SHAPE_MORPH = 0.45

    def __init__(self, scale=RAYON, initial="idle", breathe=True):
        """breathe=False drops bloub's tiny body drift and breath, so on the LCD
        only the eyes change between frames (far less to send over SPI)."""
        self.scale = scale
        self.breathe = breathe
        self.cur = initial
        self.prev = None
        self.frozen = None  # composite pose frozen when a change lands mid-fade
        self.t_cur = 0.0
        self.t_prev = 0.0
        self.blink_at = -10.0
        self.shape = self.shape_prev = None
        self.shape_at = -10.0
        self.expr = self.expr_prev = None
        self.expr_at = -10.0

    @property
    def state(self):
        return self.cur

    # --- timestamped setters -------------------------------------------------
    def set_expression(self, expr, now=0.0):
        if expr is self.expr:
            return
        self.expr_prev, self.expr, self.expr_at = self.expr, expr, now

    def set_shape(self, radii, now=0.0):
        if radii is self.shape:
            return
        self.shape_prev, self.shape, self.shape_at = self.shape, radii, now

    def set_state(self, state_id, now):
        if state_id == self.cur:
            return
        if state_id not in STATE_BY_ID:
            raise ValueError(f"unknown state {state_id!r}; choose from {', '.join(STATE_BY_ID)}")
        mid_fade = self.prev is not None and now - self.t_cur < STATE_BY_ID[self.cur].morph
        self.frozen = self._composite(now) if mid_fade else None
        self.prev, self.t_prev = self.cur, self.t_cur
        self.cur, self.t_cur = state_id, now
        if STATE_BY_ID[state_id].blink_in:  # shape changes hide behind a blink
            self.blink_at = now

    # --- morphs in progress ----------------------------------------------------
    def _expr_at_time(self, now):
        to, frm = self.expr, self.expr_prev
        if to is None or frm is None:
            return to
        k = (now - self.expr_at) / self.SHAPE_MORPH
        return to if k >= 1 else blend_expression(frm, to, ease_out_quint(clamp(k)))

    def _shape_at_time(self, now):
        to, frm = self.shape, self.shape_prev
        if to is None or frm is None:
            return to
        k = (now - self.shape_at) / self.SHAPE_MORPH
        if k >= 1:
            return to
        t = ease_out_quint(clamp(k))
        return [lerp(a, b, t) for a, b in zip(frm, to)]

    def _posed(self, d, t, shape, expr):
        pose = d.pose(t)
        if d.base_body and shape is not None:
            pose.sil = replace(pose.sil, radii=shape)
        if d.base_face and expr is not None:
            pose.gaze, pose.split, pose.eyes = dict(expr["gaze"]), expr["split"], expr["eyes"]
        return pose

    def _origin(self, now, shape, expr):
        if self.frozen is not None:
            return self.frozen
        if self.prev is None:
            return None
        return self._posed(STATE_BY_ID[self.prev], max(0.0, now - self.t_prev), shape, expr)

    def _composite(self, now):
        d = STATE_BY_ID[self.cur]
        shape, expr = self._shape_at_time(now), self._expr_at_time(now)
        pose = self._posed(d, max(0.0, now - self.t_cur), shape, expr)
        since = now - self.t_cur
        if since >= d.morph:
            return pose
        origin = self._origin(now, shape, expr)
        return pose if origin is None else _blend_pose(origin, pose, ease_out_quint(clamp(since / d.morph)))

    # --- one frame -------------------------------------------------------------
    def sample(self, now):
        R = self.scale
        d = STATE_BY_ID[self.cur]
        shape, expr = self._shape_at_time(now), self._expr_at_time(now)
        pose = self._posed(d, max(0.0, now - self.t_cur), shape, expr)

        since = now - self.t_cur
        origin = self._origin(now, shape, expr) if since < d.morph else None
        if origin is not None:
            pose = _blend_pose(origin, pose, ease_out_quint(clamp(since / d.morph)))

        # idle life: gaze drift, blinks
        alive = pose.eye_alpha > 0.01
        life = liveliness(now, wander=1.0 if alive else 0.0, blink=alive, float_=self.breathe)
        gaze = {
            "yaw": pose.gaze["yaw"] + life["dyaw"],
            "pitch": pose.gaze["pitch"] + life["dpitch"],
            "roll": pose.gaze["roll"] + life["droll"],
        }
        forced = clamp((now - self.blink_at) / 0.2)  # blink triggered by a state change
        lid = min(life["lid"], abs(forced * 2 - 1) if forced < 1 else 1.0)
        offx = pose.offx + life["driftx"]
        offy = pose.offy + life["drifty"]

        # body
        sil = replace(pose.sil, cx=pose.sil.cx + offx, cy=pose.sil.cy + offy, sy=pose.sil.sy * life["breath"])
        body = to_points(sil, R)

        # eyes: they live on a sphere of radius 1, pulled in to the real body radius
        eyes = []
        if pose.eye_alpha > 0.01:
            for e, cfg in zip(eye_poses(gaze, R, pose.split), pose.eyes):
                if e["depth"] <= 0.02:
                    continue
                fit = radius_at_angle(pose.sil.radii, math.atan2(e["y"], e["x"]) - pose.sil.rot)
                phi = math.radians(cfg.get("tilt", 0.0))
                cp, sp = math.cos(phi), math.sin(phi)
                ax, ay = e["a"] * cp + e["c"] * sp, e["b"] * cp + e["d"] * sp
                cx2, cy2 = -e["a"] * sp + e["c"] * cp, -e["b"] * sp + e["d"] * cp
                k = blink_scale(min(lid, cfg["open"]))  # vertical squash in screen space
                eyes.append({
                    "w": cfg["w"] * R,
                    "h": cfg["h"] * R,
                    "m": (ax, ay * k, cx2, cy2 * k, e["x"] * fit + offx * R, e["y"] * fit + offy * R),
                    "alpha": pose.eye_alpha * clamp(e["depth"] / 0.12),
                })

        dots = []
        for p in pose.dots:
            if p["opacity"] <= 0.01 or p["r"] <= 0.0005:
                continue
            x, y = (p["x"] + offx) * R, (p["y"] + offy) * R
            dot = {"x": x, "y": y, "r": p["r"] * R, "opacity": p["opacity"]}
            if "poly" in p:  # a shaped dot (alert's teardrop), rotated about its centre
                c, s = math.cos(p.get("rot", 0.0)), math.sin(p.get("rot", 0.0))
                dot["poly"] = [(x + (px * c - py * s) * R, y + (px * s + py * c) * R) for px, py in p["poly"]]
            dots.append(dot)
        arcs = [arc_render(a["seed"], a["t"], R, a["opacity"]) for a in pose.arcs if a["opacity"] > 0.01]

        notif = notch = None
        if pose.notif:
            n = pose.notif
            fit = radius_at_angle(pose.sil.radii, math.atan2(n["y"], n["x"]) - pose.sil.rot)
            nx, ny = (n["x"] * fit + offx) * R, (n["y"] * fit + offy) * R
            notif = {"x": nx, "y": ny, "r": n["r"] * R}
            notch = {"x": nx, "y": ny, "r": n["notch"] * R}

        return Frame(body, pose.body_alpha, eyes, dots, notif, notch, arcs, pose.dots_behind)


# ============================================================================
# Drawing  (from render.py)
# Draws an engine Frame into a Pillow image, like bloub's BloubBot.vue layers.
#
# The body is filled with the bot colour; the eyes (and the notification notch)
# are holes cut into it, so the background shows through them.
# ============================================================================

def _rgb(hex_color):
    v = int(hex_color.lstrip("#"), 16)
    return (v >> 16) & 255, (v >> 8) & 255, v & 255


class Renderer:
    def __init__(self, size=(480, 320), color="#0a0a0c", paper="#f9f9f9", view=120.0, supersample=2):
        """`view`: how many viewBox units fit from the centre to the short edge
        (the ball radius is 100, so 120 leaves a small margin)."""
        self.size = size
        self.ss = supersample
        self.view = view
        self.color = color
        self.paper = paper

    def _to_px(self, x, y):
        w, h = self.size
        k = (min(w, h) / 2) / self.view * self.ss
        return w * self.ss / 2 + x * k, h * self.ss / 2 + y * k

    def _circle(self, draw, x, y, r, fill):
        cx, cy = self._to_px(x, y)
        k = (min(self.size) / 2) / self.view * self.ss
        draw.ellipse((cx - r * k, cy - r * k, cx + r * k, cy + r * k), fill=fill)

    def draw(self, frame):
        big = (self.size[0] * self.ss, self.size[1] * self.ss)

        # body coverage, with the eyes and notch cut out
        ink = Image.new("L", big, 0)
        if frame.body_alpha > 0.01:
            ImageDraw.Draw(ink).polygon(
                [self._to_px(x, y) for x, y in smooth_closed(frame.body)], fill=round(255 * frame.body_alpha)
            )
            holes = Image.new("L", big, 0)
            hd = ImageDraw.Draw(holes)
            for e in frame.eyes:
                a, b, c, d, ex, ey = e["m"]
                pts = [self._to_px(a * x + c * y + ex, b * x + d * y + ey) for x, y in capsule_points(e["w"], e["h"])]
                hd.polygon(pts, fill=round(255 * e["alpha"]))
            if frame.notch:
                self._circle(hd, frame.notch["x"], frame.notch["y"], frame.notch["r"], 255)
            ink = ImageChops.subtract(ink, holes)

        # dots (thinking, "!", burst specks) are drawn in the body colour
        dots = None
        if frame.dots:
            dots = Image.new("L", big, 0)
            dd = ImageDraw.Draw(dots)
            for p in frame.dots:
                if "poly" in p:
                    dd.polygon([self._to_px(x, y) for x, y in p["poly"]], fill=round(255 * p["opacity"]))
                else:
                    self._circle(dd, p["x"], p["y"], p["r"], round(255 * p["opacity"]))
            if not frame.dots_behind:
                ink = ImageChops.lighter(ink, dots)

        # back to front: paper, far half of the ribbons, specks, body, near half
        out = Image.new("RGB", self.size, _rgb(self.paper))
        self._arcs(out, frame.arcs, "back")
        if dots is not None and frame.dots_behind:
            out.paste(_rgb(self.color), (0, 0, *self.size), self._small(dots))
        out.paste(_rgb(self.color), (0, 0, *self.size), self._small(ink))
        self._arcs(out, frame.arcs, "front")

        if frame.notif:
            blue = Image.new("L", big, 0)
            n = frame.notif
            self._circle(ImageDraw.Draw(blue), n["x"], n["y"], n["r"], 255)
            out.paste(_rgb(NOTIF_BLUE), (0, 0, *self.size), self._small(blue))
        return out

    def _small(self, im):
        return im.reduce(self.ss) if self.ss > 1 else im

    def _arcs(self, out, arcs, side):
        """Stroke one half (front or back) of every ribbon onto `out`, each
        segment coloured from its gradient, with round joints."""
        if not any(a[side] for a in arcs):
            return
        layer = Image.new("RGBA", (self.size[0] * self.ss, self.size[1] * self.ss), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        k = (min(self.size) / 2) / self.view * self.ss
        for a in arcs:
            alpha = round(255 * a["opacity"])
            w = max(1.0, a["width"] * k)
            (x1, y1), (x2, y2) = a["grad"]
            gx, gy = x2 - x1, y2 - y1
            g2 = gx * gx + gy * gy or 1.0
            s0, s1, s2 = a["stops"]
            for line in a[side]:
                for i, (x, y) in enumerate(line):
                    u = clamp(((x - x1) * gx + (y - y1) * gy) / g2)
                    lo, hi, f = (s0, s1, u * 2) if u < 0.5 else (s1, s2, u * 2 - 1)
                    fill = tuple(round(lerp(p, q, f)) for p, q in zip(lo, hi)) + (alpha,)
                    px, py = self._to_px(x, y)
                    if i:
                        draw.line([self._to_px(*line[i - 1]), (px, py)], fill=fill, width=round(w))
                    draw.ellipse((px - w / 2, py - w / 2, px + w / 2, py + w / 2), fill=fill)
        layer = self._small(layer)
        out.paste(layer, (0, 0), layer)
