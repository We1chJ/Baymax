#!/usr/bin/env python3
"""Live heart rate on the Pi: Pi camera -> POS rPPG -> camera picture with BPM on the LCD.

The Pi version of live_hr.py: same face crop and BPM estimate, but frames come from
Picamera2 and the picture goes to the LCD instead of a desktop window.

Run with the Pi's system Python (Picamera2 only works there):
    sudo apt install -y python3-picamera2 python3-opencv python3-scipy python3-skimage python3-sklearn
    sudo systemctl stop baymax                      # the face also draws on the LCD
    /usr/bin/python3 rPPg/live_hr_pi.py             # add --rotate 90/180/270 if sideways
    /usr/bin/python3 rPPg/live_hr_pi.py --no-lcd    # BPM in the terminal only
Ctrl+C to quit, then: sudo systemctl start baymax
"""
import argparse
import sys
import time
from collections import deque
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from scipy.signal import butter, filtfilt

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # so `baymax.screen` imports

from unsupervised_methods.methods.POS_WANG import POS_WANG  # noqa: E402

WINDOW_SEC = 10          # how much history each estimate uses
SIZE = 72                # face crop size fed to the algorithm
LOW, HIGH = 0.7, 3.0     # 42-180 BPM
CAM_SIZE = (640, 480)
CAM_FPS = 30
SHOW_EVERY = 3           # the SPI LCD manages ~5 full frames/s, so drawing more only slows capture


def estimate_bpm(frames_arr, fs):
    bvp = np.asarray(POS_WANG(frames_arr, fs)).flatten()
    b, a = butter(2, [LOW / (fs / 2), HIGH / (fs / 2)], btype="band")
    bvp = filtfilt(b, a, bvp)
    nfft = 8192
    spec = np.abs(np.fft.rfft(bvp * np.hanning(len(bvp)), n=nfft))
    freqs = np.fft.rfftfreq(nfft, d=1 / fs)
    mask = (freqs >= LOW) & (freqs <= HIGH)
    return 60 * freqs[mask][np.argmax(spec[mask])]


def main():
    p = argparse.ArgumentParser(description="Live rPPG heart rate on the Pi")
    p.add_argument("--device", default="/dev/fb0")
    p.add_argument("--rotate", type=int, choices=[0, 90, 180, 270], default=0)
    p.add_argument("--no-lcd", action="store_true", help="don't draw, just print BPM")
    args = p.parse_args()

    from picamera2 import Picamera2

    face_cascade = cv2.CascadeClassifier(str(HERE / "dataset" / "haarcascade_frontalface_default.xml"))
    lcd = None
    if not args.no_lcd:
        from baymax.screen import FramebufferOutput
        lcd = FramebufferOutput(args.device, rotate=args.rotate)

    cam = Picamera2()
    frame_us = int(1e6 / CAM_FPS)
    # "RGB888" arrays come out in B, G, R order, which is what OpenCV expects
    cam.configure(cam.create_video_configuration(main={"size": CAM_SIZE, "format": "RGB888"},
                                                 controls={"FrameDurationLimits": (frame_us, frame_us)}))
    cam.start()

    frames = deque()         # cropped face frames (RGB)
    times = deque()          # timestamps
    box = None
    bpm_text = "Measuring..."
    last_est = 0.0
    n = 0
    last_print, count = time.monotonic(), 0

    try:
        while True:
            img = cam.capture_array("main")
            now = time.monotonic()
            n += 1
            count += 1

            if box is None or n % 15 == 0:   # re-detect face every 15 frames
                gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                faces = face_cascade.detectMultiScale(gray, 1.1, 5, minSize=(100, 100))
                if len(faces):
                    box = max(faces, key=lambda f: f[2] * f[3])

            if box is not None:
                x, y, w, h = box
                cx, cy, s = x + w // 2, y + h // 2, int(max(w, h) * 1.5)
                x0, y0 = max(cx - s // 2, 0), max(cy - s // 2, 0)
                crop = img[y0:y0 + s, x0:x0 + s]
                if crop.size:
                    crop = cv2.resize(crop, (SIZE, SIZE))
                    frames.append(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB).astype(np.float32))
                    times.append(now)
                    cv2.rectangle(img, (x0, y0), (x0 + s, y0 + s), (0, 255, 0), 2)

            while times and now - times[0] > WINDOW_SEC:
                frames.popleft(); times.popleft()

            span = times[-1] - times[0] if len(times) > 1 else 0
            if span >= 6 and now - last_est >= 1.0:       # need ~6 s before first estimate
                fs = (len(times) - 1) / span              # actual measured frame rate
                try:
                    bpm_text = f"{estimate_bpm(np.array(frames), fs):.0f} BPM"
                except Exception as e:
                    bpm_text = f"error: {e}"
                last_est = now

            if lcd and n % SHOW_EVERY == 0:
                cv2.putText(img, bpm_text, (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 255, 0), 3)
                rgb = cv2.cvtColor(cv2.resize(img, lcd.size), cv2.COLOR_BGR2RGB)
                lcd.show(Image.fromarray(rgb))

            if now - last_print >= 1.0:
                print(f"[{time.strftime('%H:%M:%S')}] {bpm_text:>14}   camera {count / (now - last_print):4.1f} fps"
                      f"   face {'yes' if box is not None else 'no '}", flush=True)
                last_print, count = now, 0
    except KeyboardInterrupt:
        pass
    finally:
        cam.stop()


if __name__ == "__main__":
    main()
