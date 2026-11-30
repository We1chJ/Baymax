"""Where frames go: a tkinter window (Mac) or the Linux framebuffer (Pi LCD)."""
import os
import time
from pathlib import Path

import numpy as np
from PIL import Image


class FramebufferOutput:
    """Writes frames to /dev/fb0. Only the rows that changed are sent, which keeps
    the slow SPI link from being the bottleneck when just the eyes move."""

    # clockwise degrees -> Pillow transpose (Pillow's ROTATE_* turn anticlockwise)
    _TURN = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}

    def __init__(self, device="/dev/fb0", rotate=0):
        """rotate: turn the picture 90/180/270 degrees clockwise before sending it,
        for when the screen driver ignores the rotate= setting in config.txt."""
        sysfs = Path("/sys/class/graphics") / Path(device).name
        self.bpp = int((sysfs / "bits_per_pixel").read_text())
        w, h = (int(v) for v in (sysfs / "virtual_size").read_text().split(","))
        self.rotate = rotate
        # the size the face is drawn at; a quarter turn swaps width and height
        self.size = (h, w) if rotate in (90, 270) else (w, h)
        self.stride = int((sysfs / "stride").read_text())
        if self.bpp not in (16, 32):
            raise SystemExit(f"unsupported framebuffer depth: {self.bpp} bpp")
        self.fd = os.open(device, os.O_RDWR)
        self.prev = None

    def _rows(self, img):
        a = np.asarray(img, dtype=np.uint8)
        if self.bpp == 16:  # RGB565, little-endian
            r, g, b = (a[..., i].astype(np.uint16) for i in range(3))
            px = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
            rows = px.astype("<u2").view(np.uint8).reshape(a.shape[0], -1)
        else:  # XRGB8888 is stored as B, G, R, X
            x = np.full(a.shape[:2], 255, np.uint8)
            rows = np.dstack([a[..., 2], a[..., 1], a[..., 0], x]).reshape(a.shape[0], -1)
        if self.stride > rows.shape[1]:
            rows = np.pad(rows, ((0, 0), (0, self.stride - rows.shape[1])))
        return rows

    def show(self, img):
        if self.rotate:
            img = img.transpose(self._TURN[self.rotate])
        rows = self._rows(img)
        if self.prev is None:
            y0, y1 = 0, rows.shape[0]
        else:
            changed = np.flatnonzero(np.any(rows != self.prev, axis=1))
            if changed.size == 0:
                return
            y0, y1 = int(changed[0]), int(changed[-1]) + 1
        os.pwrite(self.fd, rows[y0:y1].tobytes(), y0 * self.stride)
        self.prev = rows

    def run(self, app, fps):
        period = 1.0 / fps
        try:
            while True:
                start = time.monotonic()
                app.poll_commands()
                self.show(app.render())
                time.sleep(max(0.0, period - (time.monotonic() - start)))
        except KeyboardInterrupt:
            pass


class WindowOutput:
    """A plain tkinter window, for testing on the Mac. Keys:
    Left/Right = state, e = expression, s = shape, c = colour, q = quit."""

    def __init__(self, size):
        self.size = size

    def run(self, app, fps):
        import tkinter as tk
        from PIL import ImageTk

        root = tk.Tk()
        label = tk.Label(root, bd=0, highlightthickness=0)
        label.pack()

        def key(event):
            if event.keysym in ("q", "Escape"):
                root.destroy()
                return
            app.handle_key(event.keysym)

        root.bind("<Key>", key)

        def tick():
            start = time.monotonic()
            app.poll_commands()
            photo = ImageTk.PhotoImage(app.render())
            label.configure(image=photo)
            label.image = photo  # keep a reference or Tk drops it
            root.title(app.describe())
            delay = max(1, int((1.0 / fps - (time.monotonic() - start)) * 1000))
            root.after(delay, tick)

        tick()
        root.mainloop()
