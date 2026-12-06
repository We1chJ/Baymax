import time
from collections import deque

import cv2
import numpy as np
from scipy.signal import butter, filtfilt

from unsupervised_methods.methods.POS_WANG import POS_WANG

WINDOW_SEC = 10
SIZE = 72
LOW, HIGH = 0.7, 3.0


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
    face_cascade = cv2.CascadeClassifier(
        cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    cap = cv2.VideoCapture(0)
    # ... the rest of your loop, unchanged, indented one level ...
    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()