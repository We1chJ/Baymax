import time
from collections import deque

import cv2
import numpy as np
from scipy.signal import butter, filtfilt

from unsupervised_methods.methods.POS_WANG import POS_WANG

WINDOW_SEC = 10          # how much history each estimate uses
SIZE = 72                # face crop size fed to the algorithm
LOW, HIGH = 0.7, 3.0     # 42-180 BPM

face_cascade = cv2.CascadeClassifier(
    cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
cap = cv2.VideoCapture(0)

frames = deque()         # cropped face frames (RGB)
times = deque()          # timestamps
box = None
bpm_text = "Measuring..."
last_est = 0
n = 0

def estimate_bpm(frames_arr, fs):
    bvp = np.asarray(POS_WANG(frames_arr, fs)).flatten()
    b, a = butter(2, [LOW / (fs / 2), HIGH / (fs / 2)], btype="band")
    bvp = filtfilt(b, a, bvp)
    nfft = 8192
    spec = np.abs(np.fft.rfft(bvp * np.hanning(len(bvp)), n=nfft))
    freqs = np.fft.rfftfreq(nfft, d=1 / fs)
    mask = (freqs >= LOW) & (freqs <= HIGH)
    return 60 * freqs[mask][np.argmax(spec[mask])]

while True:
    ok, img = cap.read()
    if not ok:
        break
    now = time.time()
    n += 1

    if box is None or n % 15 == 0:   # re-detect face every 15 frames
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        faces = face_cascade.detectMultiScale(gray, 1.1, 5, minSize=(100, 100))
        if len(faces):
            box = max(faces, key=lambda f: f[2] * f[3])

    if box is not None:
        x, y, w, h = box
        # enlarge box slightly, as the toolbox does (large box coef ~1.5)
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

    cv2.putText(img, bpm_text, (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 255, 0), 3)
    cv2.imshow("rPPG live", img)
    if cv2.waitKey(1) & 0xFF == ord("q"):
        break

cap.release()
cv2.destroyAllWindows() 