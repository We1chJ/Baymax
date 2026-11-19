"""Draws an engine Frame into a Pillow image, like bloub's BloubBot.vue layers.

The body is filled with the bot colour; the eyes (and the notification notch)
are holes cut into it, so the background shows through them.
"""
from PIL import Image, ImageChops, ImageDraw

from .shape import capsule_points, smooth_closed
from .states import NOTIF_BLUE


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

        # dots (thinking, "!") are drawn in the body colour
        if frame.dots:
            dots = Image.new("L", big, 0)
            dd = ImageDraw.Draw(dots)
            for p in frame.dots:
                self._circle(dd, p["x"], p["y"], p["r"], round(255 * p["opacity"]))
            ink = ImageChops.lighter(ink, dots)

        out = Image.new("RGB", self.size, _rgb(self.paper))
        out.paste(_rgb(self.color), (0, 0, *self.size), ink.reduce(self.ss) if self.ss > 1 else ink)

        if frame.notif:
            blue = Image.new("L", big, 0)
            n = frame.notif
            self._circle(ImageDraw.Draw(blue), n["x"], n["y"], n["r"], 255)
            out.paste(_rgb(NOTIF_BLUE), (0, 0, *self.size), blue.reduce(self.ss) if self.ss > 1 else blue)
        return out
