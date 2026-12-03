#!/usr/bin/env python3
import queue
import threading
import time
from collections import deque

import numpy as np
import pyaudio
import webrtcvad
from faster_whisper import WhisperModel

# --- Parameters ---
SAMPLE_RATE = 16000
FRAME_DURATION_MS = 30
FRAME_SIZE = int(SAMPLE_RATE * FRAME_DURATION_MS / 1000)
VAD_MODE = 3
SILENCE_LIMIT_SEC = 0.2
MIN_SPEECH_SEC = 0.1

# Avoid these words
AVOID_WORDS = ['Thank You.', 'Thanks for watching!', 'Thank you.', 'Cough', 
               '.', 'You']

# --- Init VAD and buffers ---
vad = webrtcvad.Vad(VAD_MODE)
speech_buffer = deque()
speech_started = False
last_speech_time = time.time()

# --- Init Thread and Queue ---
audio_queue = queue.Queue()
stop_event = threading.Event()

# --- Init Whisper model ---
device = 'cpu'  # 'cpu' or 'gpu'
compute_type = 'int8'  # 'int8' or 'float16', 'int8', 'int4'
model = WhisperModel('large-v3', device=device, compute_type=compute_type)

# --- Audio capture thread ---
def audio_capture():
    pa = pyaudio.PyAudio()
    stream = pa.open(format=pyaudio.paInt16,
                     channels=1,
                     rate=SAMPLE_RATE,
                     input=True,
                     frames_per_buffer=FRAME_SIZE)
    print(' Listening... Press Ctrl+C to stop')
    try:
        while not stop_event.is_set():
            frame = stream.read(FRAME_SIZE, exception_on_overflow=False)
            audio_queue.put(frame)
    finally:
        stream.stop_stream()
        stream.close()
        pa.terminate()

# --- Start audio capture thread ---
threading.Thread(target=audio_capture, daemon=True).start()

# --- Main loop: process queue and transcribe ---
try:
    while True:
        if audio_queue.empty():
            time.sleep(0.01)
            continue

        frame = audio_queue.get()
        is_speech = vad.is_speech(frame, SAMPLE_RATE)

        if is_speech:
            speech_buffer.append(frame)
            speech_started = True
            last_speech_time = time.time()
        elif speech_started:
            speech_duration = len(speech_buffer) * (FRAME_DURATION_MS / 1000.0)
            silence_duration = time.time() - last_speech_time

            if silence_duration > SILENCE_LIMIT_SEC:
                if speech_duration >= MIN_SPEECH_SEC:
                    audio_bytes = b''.join(speech_buffer)
                    audio_np = np.frombuffer(audio_bytes, dtype=np.int16).astype(np.float32) / 32768.0
                    segments, _ = model.transcribe(audio_np, language='en')
                    for seg in segments:
                        if seg.text.strip() not in AVOID_WORDS:
                            print(f'[{seg.start:.2f}s - {seg.end:.2f}s] {seg.text.strip()}')
                        else:
                            print('error')
                else:
                    print(f' Skipped short segment ({speech_duration:.2f}s < {MIN_SPEECH_SEC}s)')

                speech_buffer.clear()
                speech_started = False
except KeyboardInterrupt:
    print('Stopped')
finally:
    stop_event.set()