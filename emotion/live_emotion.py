#!/usr/bin/env python3
"""Live mood from the camera: webcam -> face crop -> HSEmotion (8 emotions) -> smoothed mood.

Mac first (webcam via OpenCV):
    cd emotion && python live_emotion.py
    python live_emotion.py --send        # also drive a running face (python run.py in another terminal)
q to quit.

Pipeline:
  1. OpenCV's built-in face finder (Haar cascade, same as rPPg/live_hr.py) crops the face.
  2. HSEmotion (enet_b0_8_best_vgaf, ~16 MB, downloaded to ~/.hsemotion on first run)
     scores 8 emotions.
  3. Scores are averaged over the last SMOOTH_SEC seconds and grouped into a few moods.
  4. The mood only changes when it is clearly ahead and has been held for HOLD_SEC.
  5. With --send, each mood change becomes a UDP command for the face (run.py listens on 5010).
"""
import argparse
import socket
import time
import urllib.request  # noqa: F401  hsemotion_onnx calls urllib.request but only imports urllib
from collections import deque

import cv2
import numpy as np
from hsemotion_onnx.facial_emotions import HSEmotionRecognizer

MODEL = "enet_b0_8_best_vgaf"
SMOOTH_SEC = 2.0      # average scores over this long
MIN_SCORE = 0.5       # a mood needs at least this much of the averaged score...
HOLD_SEC = 3.0        # ...and the current mood is kept at least this long
AWAY_SEC = 10.0       # no face for this long -> "away" (Baymax sleeps)

# HSEmotion's 8 emotions grouped into moods, and the Baymax expression for each mood.
MOODS = {
    "happy":     ["Happiness"],
    "calm":      ["Neutral"],
    "surprised": ["Surprise"],
    "down":      ["Sadness", "Fear"],
    "upset":     ["Anger", "Disgust", "Contempt"],
}
EXPRESSION = {"happy": "happy", "calm": "attentive", "surprised": "surprised",
              "down": "sad", "upset": "unimpressed"}


def send(text, port):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(text.encode(), ("127.0.0.1", port))


def main():
    p = argparse.ArgumentParser(description="Live mood from the camera")
    p.add_argument("--camera", type=int, default=0, help="OpenCV camera index")
    p.add_argument("--send", action="store_true", help="send mood changes to a running face (run.py)")
    p.add_argument("--port", type=int, default=5010, help="the face's UDP command port")
    args = p.parse_args()

    fer = HSEmotionRecognizer(model_name=MODEL)
    labels = [fer.idx_to_class[i] for i in range(len(fer.idx_to_class))]
    face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    cap = cv2.VideoCapture(args.camera)
    if not cap.isOpened():
        raise SystemExit(f"Could not open camera {args.camera}. On a Mac, allow camera access for "
                         "your terminal app in System Settings > Privacy & Security > Camera.")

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

    while True:
        ok, img = cap.read()
        if not ok:
            break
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

        # draw: mood, fps and the 8 averaged scores as bars
        fps_n += 1
        if now - fps_t >= 1.0:
            fps, fps_n, fps_t = fps_n / (now - fps_t), 0, now
        cv2.putText(img, f"mood: {mood or '...'}", (20, 45), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 0), 3)
        cv2.putText(img, f"{fps:.0f} fps", (20, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
        for i, (label, v) in enumerate(zip(labels, avg)):
            y0 = 110 + i * 28
            cv2.rectangle(img, (130, y0), (130 + int(200 * v), y0 + 18), (0, 200, 255), -1)
            cv2.putText(img, f"{label}", (20, y0 + 15), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)

        cv2.imshow("Baymax mood", img)
        if cv2.waitKey(1) & 0xFF == ord("q"):
            break

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
