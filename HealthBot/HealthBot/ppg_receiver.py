"""
Receive heart-rate / SpO2 packets from the ESP32 PPG sensor (MAX32664) over UDP.

Use it from other code (e.g. the HealthBot node):

    from ppg_receiver import Ppg
    ppg = Ppg()               # starts a background thread, returns right away
    bpm = ppg.heart_rate()         # latest good BPM, or 0 if none

Or run it on its own to watch / log the data:

    python ppg_receiver.py --csv ppg_log.csv

Packet layout (little-endian, 18 bytes) - must match PpgPacket in the ESP32 sketch:
    char[4] magic "PPG0", uint32 seq, uint32 esp_ms, uint16 heartRate,
    uint8 confidence, uint16 oxygen, uint8 status (3 = finger detected)
"""
import argparse
import csv
import socket
import struct
import threading
import time

PPG_PORT = 5008
FMT = '<4sIIHBHB'
SIZE = struct.calcsize(FMT)  # 18
STATUS = {0: 'no object', 1: 'object', 2: 'not a finger', 3: 'finger'}
FINGER = 3


class Ppg:
    """Keeps the latest PPG reading from the ESP32, updated by a background thread."""

    def __init__(self, port: int = PPG_PORT, csv_path: str = None, verbose: bool = False):
        self.verbose = verbose
        self.latest = None          # dict of the last packet, or None
        self.latest_time = 0.0      # time.time() when it arrived
        self._lock = threading.Lock()
        self._csv = None
        if csv_path:
            f = open(csv_path, 'w', newline='')
            self._csv = (f, csv.writer(f))
            self._csv[1].writerow(['pc_time', 'esp_ms', 'seq', 'heart_rate',
                                   'confidence', 'oxygen', 'status'])

        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(('0.0.0.0', port))
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            data, addr = self._sock.recvfrom(1024)
            if len(data) < SIZE or data[:4] != b'PPG0':
                continue
            _, seq, esp_ms, hr, conf, spo2, status = struct.unpack(FMT, data[:SIZE])
            now = time.time()
            reading = {'seq': seq, 'esp_ms': esp_ms, 'heart_rate': hr,
                       'confidence': conf, 'oxygen': spo2, 'status': status,
                       'ip': addr[0]}
            with self._lock:
                self.latest = reading
                self.latest_time = now
            if self._csv:
                self._csv[1].writerow([f'{now:.3f}', esp_ms, seq, hr, conf, spo2, status])
                self._csv[0].flush()
            if self.verbose:
                print(f'HR {hr:3d} BPM  conf {conf:3d}%  SpO2 {spo2:3d}%  '
                      f'[{STATUS.get(status, status)}]  from {addr[0]}')

    def reading(self, max_age: float = 3.0):
        """Return the latest packet as a dict, or None if nothing arrived in max_age seconds."""
        with self._lock:
            if self.latest is None or time.time() - self.latest_time > max_age:
                return None
            return dict(self.latest)

    def finger_on(self) -> bool:
        """True if the sensor currently detects a finger."""
        r = self.reading()
        return r is not None and r['status'] == FINGER

    def heart_rate(self, min_confidence: int = 50, max_age: float = 3.0) -> float:
        """Latest heart rate in BPM, or 0 if no finger, low confidence or stale data."""
        r = self.reading(max_age)
        if r is None or r['status'] != FINGER or r['confidence'] < min_confidence:
            return 0
        return float(r['heart_rate'])

    def oxygen(self, min_confidence: int = 50, max_age: float = 3.0) -> float:
        """Latest SpO2 in %, or 0 under the same conditions as heart_rate()."""
        r = self.reading(max_age)
        if r is None or r['status'] != FINGER or r['confidence'] < min_confidence:
            return 0
        return float(r['oxygen'])


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=PPG_PORT)
    ap.add_argument('--csv', default=None)
    args = ap.parse_args()
    Ppg(args.port, args.csv, verbose=True)
    print(f'Listening for PPG data on UDP port {args.port}  (Ctrl+C to stop)')
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print('\nStopped.')