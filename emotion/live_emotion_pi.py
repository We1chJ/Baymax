#!/usr/bin/env python3
"""Live mood on the Pi: Pi camera -> face crop -> HSEmotion -> mood, shown on the LCD.

The Pi version of live_emotion.py. The model, moods, smoothing and send() are imported from
it, so both stay in step; here frames come from Picamera2 and the picture goes to the LCD.

Setup on the Pi, once (Picamera2 only works with the system Python, so the venv borrows its packages):
    sudo apt install -y python3-picamera2 python3-opencv python3-venv
    python3 -m venv --system-site-packages ~/baymax-venv
    ~/baymax-venv/bin/pip install onnxruntime onnx
    ~/baymax-venv/bin/pip install --no-deps hsemotion-onnx     # --no-deps: keep apt's OpenCV
Run:
    sudo systemctl stop baymax                                     # the camera view uses the LCD
    ~/baymax-venv/bin/python emotion/live_emotion_pi.py            # add --rotate 90/180/270 if sideways
    ~/baymax-venv/bin/python emotion/live_emotion_pi.py --no-lcd --send   # face stays on the LCD and reacts
Ctrl+C to quit.
"""
import argparse
import sys
import time
from collections import deque
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))  # so `baymax.screen` imports

from hsemotion_onnx.facial_emotions import HSEmotionRecognizer  # noqa: E402
from live_emotion import (AWAY_SEC, EXPRESSION, HOLD_SEC, MIN_SCORE, MODEL, MOODS,  # noqa: E402
                          SMOOTH_SEC, send)


def main():
    p = argparse.ArgumentParser(description="Live mood from the Pi camera")
    p.add_argument("--device", default="/dev/fb0")
    p.add_argument("--rotate", type=int, choices=[0, 90, 180, 270], default=0)
    p.add_argument("--no-lcd", action="store_true", help="don't draw, just print the mood")
    p.add_argument("--send", action="store_true", help="send mood changes to the running face (run.py)")
    p.add_argument("--port", type=int, default=5010, help="the face's UDP command port")
    args = p.parse_args()

    from picamera2 import Picamera2

    fer = HSEmotionRecognizer(model_name=MODEL)
    labels = [fer.idx_to_class[i] for i in range(len(fer.idx_to_class))]
    # the repo's copy, since apt's OpenCV may not ship cv2.data
    face_cascade = cv2.CascadeClassifier(str(REPO / "rPPg" / "dataset" / "haarcascade_frontalface_default.xml"))
    lcd = None
    if not args.no_lcd:
        from baymax.screen import FramebufferOutput
        lcd = FramebufferOutput(args.device, rotate=args.rotate)

    cam = Picamera2()
    # "RGB888" arrays come out in B, G, R order, which is what OpenCV expects
    cam.configure(cam.create_preview_configuration(main={"size": (640, 480), "format": "RGB888"}))
    cam.start()

    history = deque()           # (time, scores) for the last SMOOTH_SEC
    mood, mood_since = None, 0.0
    last_face = time.monotonic()
    fps, fps_n, fps_t = 0.0, 0, time.monotonic()

    def set_mood(new, now):
        nonlocal mood, mood_since
        print(f"[{time.strftime('%H:%M:%S')}] mood: {mood or '-'} -> {new}", flush=True)
        if args.send:
            if new == "away":
                send("state sleep", args.port)
            else:
                if mood in (None, "away"):
                    send("state idle", args.port)   # expressions only show in the idle state
                send(f"expression {EXPRESSION[new]}", args.port)
        mood, mood_since = new, now

    try:
        while True:
            img = cam.capture_array("main")
            now = time.monotonic()

            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            faces = face_cascade.detectMultiScale(gray, 1.1, 5, minSize=(100, 100))
            if len(faces):
                x, y, w, h = max(faces, key=lambda f: f[2] * f[3])   # biggest face
                face = cv2.cvtColor(img[y:y + h, x:x + w], cv2.COLOR_BGR2RGB)   # HSEmotion wants RGB
                _, scores = fer.predict_emotions(face, logits=False)
                history.append((now, scores))
                last_face = now
                cv2.rectangle(img, (x, y), (x + w, y + h), (0, 255, 0), 2)

            while history and now - history[0][0] > SMOOTH_SEC:
                history.popleft()

            # pick the mood
            if history:
                avg = np.mean([s for _, s in history], axis=0)
                mood_scores = {m: sum(avg[labels.index(e)] for e in es) for m, es in MOODS.items()}
                best = max(mood_scores, key=mood_scores.get)
                if (best != mood and mood_scores[best] >= MIN_SCORE
                        and (mood in (None, "away") or now - mood_since >= HOLD_SEC)):
                    set_mood(best, now)
            else:
                avg = np.zeros(len(labels))
                if now - last_face >= AWAY_SEC and mood != "away":
                    set_mood("away", now)

            fps_n += 1
            if now - fps_t >= 1.0:
                fps, fps_n, fps_t = fps_n / (now - fps_t), 0, now
                top = labels[int(np.argmax(avg))] if history else "-"
                print(f"[{time.strftime('%H:%M:%S')}] mood {mood or '...':>9}   top {top:>9}   "
                      f"{fps:4.1f} fps   face {'yes' if history else 'no '}", flush=True)

            # draw: mood, fps and the 8 averaged scores as bars (same as the Mac window)
            if lcd:
                cv2.putText(img, f"mood: {mood or '...'}", (20, 45), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 0), 3)
                cv2.putText(img, f"{fps:.0f} fps", (20, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
                for i, (label, v) in enumerate(zip(labels, avg)):
                    y0 = 110 + i * 28
                    cv2.rectangle(img, (130, y0), (130 + int(200 * v), y0 + 18), (0, 200, 255), -1)
                    cv2.putText(img, f"{label}", (20, y0 + 15), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)
                rgb = cv2.cvtColor(cv2.resize(img, lcd.size), cv2.COLOR_BGR2RGB)
                lcd.show(Image.fromarray(rgb))
    except KeyboardInterrupt:
        pass
    finally:
        cam.stop()


if __name__ == "__main__":
    main()
