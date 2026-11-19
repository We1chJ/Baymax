"""The bot engine. Port of bloub's src/bot/engine.ts (minus pointer gaze and eyefit).

`sample(now)` is a pure function of time: setters are timestamped, and
sampling never changes state, so dropping frames never makes the motion slip.
"""
import math
from dataclasses import dataclass, replace

from .expressions import blend_expression, lerp_eye
from .face import blink_scale, eye_poses, liveliness
from .mathutil import clamp, ease_out_quint, lerp
from .shape import Silhouette, blend, radius_at_angle, to_points
from .states import STATE_BY_ID, Pose

RAYON = 100  # ball radius in viewBox units (bloub's repere.ts)


@dataclass
class Frame:
    body: list  # 64 (x, y) points, viewBox units
    body_alpha: float
    eyes: list  # {'w', 'h', 'm': (a, b, c, d, e, f), 'alpha'}; eye = capsule(w, h) under SVG matrix m
    dots: list  # {'x', 'y', 'r', 'opacity'}
    notif: dict  # {'x', 'y', 'r'} or None
    notch: dict  # {'x', 'y', 'r'} or None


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

        dots = [
            {"x": (p["x"] + offx) * R, "y": (p["y"] + offy) * R, "r": p["r"] * R, "opacity": p["opacity"]}
            for p in pose.dots
            if p["opacity"] > 0.01 and p["r"] > 0.0005
        ]

        notif = notch = None
        if pose.notif:
            n = pose.notif
            fit = radius_at_angle(pose.sil.radii, math.atan2(n["y"], n["x"]) - pose.sil.rot)
            nx, ny = (n["x"] * fit + offx) * R, (n["y"] * fit + offy) * R
            notif = {"x": nx, "y": ny, "r": n["r"] * R}
            notch = {"x": nx, "y": ny, "r": n["notch"] * R}

        return Frame(body, pose.body_alpha, eyes, dots, notif, notch)
