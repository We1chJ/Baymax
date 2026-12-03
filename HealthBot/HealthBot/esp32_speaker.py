#!/usr/bin/env python3
"""Play audio on the ESP32's speaker over WiFi."""
import socket
import sys
import time

import numpy as np
from scipy.io import wavfile
from scipy.signal import resample_poly

RATE = 16000  # Hz: must match SAMPLE_RATE in esp32_mic_stream.ino
PORT = 5007   # laptop -> ESP32: speaker audio
CHUNK = 320   # samples per UDP packet (20 ms at RATE)


class Esp32Speaker:
    """
    Send audio to the ESP32's speaker over UDP.

    Attributes:
        ip (str): IP address of the ESP32 (Esp32Mic.esp_ip has it).
        sock (socket.socket): UDP socket the audio is sent from.
    """

    def __init__(self, ip):
        """
        Create the UDP socket used to reach the ESP32.

        Args:
            ip (str): IP address of the ESP32.
        """
        self.ip = ip
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def play(self, audio, rate=RATE, volume=1.0):
        """
        Play audio on the ESP32's speaker and wait until it has finished.

        Integer samples are scaled to -1..1, stereo is averaged to mono, other
        sample rates are resampled to RATE. 
        
        The result is sent one CHUNK every 20 ms, and play() returns
        about 0.3 s after the last packet, once the ESP32 has played it.

        Args:
            audio (array-format): Samples, shape (n,) or (n, channels), as
                floats in -1..1 or any integer type (e.g. int16).
            rate (int, optional): Sample rate of audio in Hz
            volume (float, optional): Gain applied before clipping; 1.0 as default
        """
        audio = np.asarray(audio)
        if np.issubdtype(audio.dtype, np.integer):
            audio = audio / np.iinfo(audio.dtype).max  # scale to -1..1
        if audio.ndim == 2:
            audio = audio.mean(axis=1)  # stereo -> mono
        if rate != RATE:
            audio = resample_poly(audio, RATE, int(rate))
        pcm = (np.clip(audio * volume, -1, 1) * 32767).astype('<i2')

        # one packet every 20 ms, in real time, so the ESP32's buffer never overflows
        start = time.monotonic()
        for i in range(0, len(pcm), CHUNK):
            time.sleep(max(0, start + i / RATE - time.monotonic()))
            self.sock.sendto(pcm[i:i + CHUNK].tobytes(), (self.ip, PORT))
        time.sleep(0.3)  # pause while ESP32 is executing command


def main():
    """
    Play a WAV file, or a 1 s 440 Hz beep, on the ESP32's speaker.

    Usage: python3 esp32_speaker.py ESP_IP [file.wav]
    """
    speaker = Esp32Speaker(sys.argv[1])
    if len(sys.argv) > 2:
        rate, audio = wavfile.read(sys.argv[2])
    else:
        rate, audio = RATE, 0.3 * np.sin(2 * np.pi * 440 * np.arange(RATE) / RATE)
    speaker.play(audio, rate)


if __name__ == '__main__':
    main()
