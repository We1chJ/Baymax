"""Customiser shapes and colours. Port of bloub's src/bot/skins.ts.

Names accept the English labels from the Grok Bots Studio (pebble, ink...) as
well as bloub's French ids (galet, encre...).
"""
from .profiles import PROFILE_SAMPLES
from .shape import (
    ANGLES,
    hull_of_circles,
    profile_from_polygon,
    regular_polygon_profile,
    superellipse_profile,
    union_of_circles_profile,
)
import math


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
_FR = {
    "cercle": "circle", "galet": "pebble", "hexagone": "hexagon", "nuage": "cloud", "goutte": "droplet",
    "encre": "ink", "brun": "brown", "rouge": "red", "ambre": "amber", "vert": "green", "bleu": "blue",
    "violet": "purple", "rose": "pink", "gris": "grey", "gray": "grey", "creme": "cream",
}


def shape_radii(name):
    name = _FR.get(name, name)
    if name not in SHAPES:
        raise ValueError(f"unknown shape {name!r}; choose from {', '.join(SHAPES)}")
    return SHAPES[name]


def color_hex(name):
    """A colour name, or any '#rrggbb' value."""
    if name.startswith("#"):
        return name
    name = _FR.get(name, name)
    if name not in COLORS:
        raise ValueError(f"unknown colour {name!r}; choose from {', '.join(COLORS)} or #rrggbb")
    return COLORS[name]
