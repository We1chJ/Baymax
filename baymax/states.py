"""Animated states. Port of the drawable subset of bloub's src/bot/states.ts.

Included: idle, thinking, wink, wide, notify, exclaim, sleep, egg, hexagon.
Not ported yet: alert, play, orbit, burst, comet (they need bloub's rings and
particles from decor.ts).
"""
import math
from dataclasses import dataclass, field
from typing import Callable

from .expressions import pair
from .face import EYE_H, EYE_SPLIT, EYE_W, REST_GAZE
from .mathutil import TAU, clamp, ease_out_cubic
from .shape import Silhouette, circle, hull_of_circles, profile_from_polygon, silhouette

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
    dots: list = field(default_factory=list)  # {'x', 'y', 'r', 'opacity'} in ball radii
    notif: dict = None  # {'x', 'y', 'r', 'notch'}


@dataclass
class StateDef:
    id: str
    duration: float  # how long it holds when cycling
    morph: float  # length of the fade into this state
    blink_in: bool  # hide the entrance behind a blink
    base_body: bool  # the chosen shape replaces the body
    base_face: bool  # the chosen expression replaces the face
    pose: Callable[[float], Pose]


def _gaze(yaw, pitch, roll):
    return {"yaw": yaw, "pitch": pitch, "roll": roll}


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
]

STATE_BY_ID = {s.id: s for s in STATES}
SEQUENCE = [s.id for s in STATES]
