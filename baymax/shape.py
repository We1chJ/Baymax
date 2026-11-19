"""Body silhouettes as radial profiles. Port of bloub's src/bot/shape.ts.

Every shape is 64 radii sampled at the same angles, so morphing between two
shapes is just a linear blend of the radii.
"""
import math
from dataclasses import dataclass

from .mathutil import TAU, lerp
from .profiles import PROFILE_SAMPLES, PROFILES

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
