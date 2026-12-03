#!/usr/bin/env python3
"""
Receive microphone audio from the ESP32 (esp32_mic_stream.ino) over WiFi.

The ESP32 streams its INMP441 microphone to this laptop's UDP port PC_PORT
as 16-bit mono audio at RATE Hz.
"""
import socket
import time
import wave

RATE = 16000     # Hz: must match SAMPLE_RATE in esp32_mic_stream.ino
PC_PORT = 5005   # ESP32 -> laptop: audio packets
ESP_PORT = 5006  # laptop -> ESP32: Handshake agreement; Optional if FIXED_PC_IP is filled in the .ino)


class Esp32Mic:
    """
    Read audio from the ESP32's microphone, one frame at a time.

    Attributes:
        sock (socket.socket): UDP socket bound to PC_PORT that the ESP32
            streams to.
        buf (bytes): Received 16-bit samples not yet returned by read().
        esp_ip (str): IP address of the ESP32
        last_hello (float): Time (seconds) when the last HELLO was sent.
    """

    def __init__(self):
        """Bind the UDP socket and wait until the ESP32 is heard from."""
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(('', PC_PORT))
        self.buf = b''
        self.esp_ip = None
        self.last_hello = 0
        print('Waiting for the ESP32 ...')
        self._receive()
        print(f'ESP32 found at {self.esp_ip}')

    def _receive(self):
        """
        Wait for one packet from the ESP32 and keep its audio.

        Audio packets start with a 12-byte header (b'AUD0', sequence number,
        sample rate, sample count) followed by the samples, which are added
        to buf. Every packet updates esp_ip, and a HELLO is sent back at most
        once a second.
        """
        data, addr = self.sock.recvfrom(2048)
        self.esp_ip = addr[0]
        if data.startswith(b'AUD0'):
            n = int.from_bytes(data[10:12], 'little')  # sample count: bytes 10-11 of the header
            self.buf += data[12:12 + 2 * n]
        if time.time() - self.last_hello > 1:
            self.sock.sendto(b'HELLO', (self.esp_ip, ESP_PORT))
            self.last_hello = time.time()

    def read(self, n):
        """
        Return the next n samples, waiting for them to arrive if needed.

        Args:
            n (int): Number of samples to return (480 is 30 ms at RATE).

        Returns:
            bytes: n 16-bit little-endian mono samples (2 * n bytes), the
                same format as pyaudio's stream.read().
        """
        while len(self.buf) < 2 * n:
            self._receive()
        out, self.buf = self.buf[:2 * n], self.buf[2 * n:]
        return out


def main():
    """Record 5 s from the ESP32 microphone to mic_test.wav in the working folder."""
    mic = Esp32Mic()
    print('Recording 5 s to mic_test.wav ...')
    with wave.open('mic_test.wav', 'wb') as f:
        f.setnchannels(1)
        f.setsampwidth(2)  # 16-bit samples
        f.setframerate(RATE)
        f.writeframes(mic.read(5 * RATE))


if __name__ == '__main__':
    main()
