#!/usr/bin/env python3
"""Run the Baymax face.

    python3 run.py                                   # window on Mac, LCD on the Pi
    python3 run.py --state wink --shape pebble --color ink --expression shy
    python3 run.py --cycle                           # play through every state
    python3 run.py --send "state wide"               # change a running face
"""
import argparse
import sys
from pathlib import Path

from baymax.app import DEFAULT_PORT, App, send


def main():
    p = argparse.ArgumentParser(description="Baymax face")
    p.add_argument("--state", default="idle")
    p.add_argument("--shape", default="circle")
    p.add_argument("--color", default="ink", help="colour name or #rrggbb")
    p.add_argument("--expression", default=None, help="resting face, e.g. shy, happy (idle only)")
    p.add_argument("--paper", default="#f9f9f9", help="background colour")
    p.add_argument("--cycle", action="store_true", help="play through all states")
    p.add_argument("--display", choices=["auto", "window", "fb"], default="auto")
    p.add_argument("--device", default="/dev/fb0")
    p.add_argument("--rotate", type=int, choices=[0, 90, 180, 270], default=0,
                   help="LCD only: turn the picture clockwise, e.g. 90 for landscape on a portrait screen")
    p.add_argument("--size", default="480x320", help="window size (the LCD uses its own size)")
    p.add_argument("--view", type=float, default=120.0, help="zoom: smaller = bigger bot (ball radius is 100)")
    p.add_argument("--fps", type=float, default=30.0)
    p.add_argument("--breathe", action="store_true",
                   help="keep bloub's tiny body drift (costs more SPI bandwidth on the LCD)")
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help="UDP command port, 0 = off")
    p.add_argument("--send", metavar="COMMAND", help="send a command to a running face and exit")
    args = p.parse_args()

    if args.send:
        send(args.send, args.port)
        return

    display = args.display
    if display == "auto":
        display = "fb" if sys.platform.startswith("linux") and Path(args.device).exists() else "window"

    if display == "fb":
        from baymax.outputs import FramebufferOutput
        out = FramebufferOutput(args.device, rotate=args.rotate)
        size = out.size
    else:
        from baymax.outputs import WindowOutput
        size = tuple(int(v) for v in args.size.lower().split("x"))
        out = WindowOutput(size)

    app = App(size, state=args.state, shape=args.shape, color=args.color, expr=args.expression,
              paper=args.paper, view=args.view, cycle=args.cycle, port=args.port, breathe=args.breathe)
    print(app.describe())
    out.run(app, args.fps)


if __name__ == "__main__":
    main()
