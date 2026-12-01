#!/usr/bin/env python3
"""Check the Arducam works: show its live picture on the LCD and print status every second.

Run on the Pi with the system Python (Picamera2 comes from apt, not the conda env):
    sudo apt install -y python3-picamera2
    sudo systemctl stop baymax                    # the face also draws on the LCD
    /usr/bin/python3 scripts/test_arducam.py
    /usr/bin/python3 scripts/test_arducam.py --rotate 90
    /usr/bin/python3 scripts/test_arducam.py --no-lcd   # status only
Ctrl+C to quit.
"""
import argparse
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # so `baymax` imports from scripts/


def main():
    p = argparse.ArgumentParser(description="Arducam connection test")
    p.add_argument("--device", default="/dev/fb0")
    p.add_argument("--rotate", type=int, choices=[0, 90, 180, 270], default=0)
    p.add_argument("--no-lcd", action="store_true", help="don't draw, just print status")
    p.add_argument("--every", type=float, default=1.0, help="seconds between status lines")
    args = p.parse_args()

    try:
        from picamera2 import Picamera2
    except ImportError:
        sys.exit("Picamera2 not found. Use /usr/bin/python3 (not the conda env) "
                 "after: sudo apt install -y python3-picamera2")

    cams = Picamera2.global_camera_info()
    if not cams:
        sys.exit("No camera found. Check the ribbon cable and /boot/firmware/config.txt, reboot, "
                 "then `rpicam-hello --list-cameras` should list it.")
    for c in cams:
        print(f"found camera: {c.get('Model', '?')}  ({c.get('Id', '?')})")

    lcd = None
    if not args.no_lcd:
        from baymax.screen import FramebufferOutput
        lcd = FramebufferOutput(args.device, rotate=args.rotate)
    size = lcd.size if lcd else (640, 400)

    cam = Picamera2()
    cam.configure(cam.create_preview_configuration(main={"size": size, "format": "RGB888"}))
    cam.start()
    print(f"streaming at {size[0]}x{size[1]}" + ("" if lcd else " (no LCD)"))

    # Frames are grabbed in a thread so a stalled camera can't freeze the status lines.
    state = {"frames": 0, "last": time.monotonic(), "error": None}
    stop = threading.Event()

    def grab():
        while not stop.is_set():
            try:
                img = cam.capture_image("main").convert("RGB")
            except Exception as err:  # report it and keep trying
                state["error"] = repr(err)
                time.sleep(0.5)
                continue
            state["frames"] += 1
            state["last"] = time.monotonic()
            state["error"] = None
            if lcd:
                lcd.show(img if img.size == size else img.resize(size))

    threading.Thread(target=grab, daemon=True).start()

    seen, t_prev = 0, time.monotonic()
    try:
        while True:
            time.sleep(args.every)
            now, n = time.monotonic(), state["frames"]
            fps = (n - seen) / (now - t_prev)
            seen, t_prev = n, now
            age = now - state["last"]
            line = (f"[{time.strftime('%H:%M:%S')}] {'OK       ' if age < 2 else 'NO FRAMES'} "
                    f"{fps:5.1f} fps  frames={n}  last frame {age:.1f}s ago")
            if state["error"]:
                line += f"  error: {state['error']}"
            print(line, flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        cam.stop()


if __name__ == "__main__":
    main()
