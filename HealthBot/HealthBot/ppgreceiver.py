"""
Receive heart-rate / SpO2 data from the ESP32 (SparkFun Bio Sensor Hub / MAX32664)
over UDP, print it, and log it to a CSV file.

Run:   python ppg_receiver.py
       python ppg_receiver.py --csv my_log.csv --min-confidence 50

Packet layout (little-endian, 18 bytes) - must match PpgPacket in the ESP32 sketch:
    char[4]  magic       "PPG0"
    uint32   seq
    uint32   esp_ms      millis() on the ESP32
    uint16   heartRate   BPM
    uint8    confidence  0-100 %
    uint16   oxygen      SpO2 %
    uint8    status      0 = no object, 1 = object, 2 = not a finger, 3 = finger detected
"""
import argparse
import csv
import socket
import struct
import time
from datetime import datetime

PPG_PORT = 5008
FMT = "<4sIIHBHB"
SIZE = struct.calcsize(FMT)  # 18
STATUS = {0: "no object", 1: "object", 2: "not a finger", 3: "finger"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=PPG_PORT)
    ap.add_argument("--csv", default=f"ppg_{datetime.now():%Y%m%d_%H%M%S}.csv")
    ap.add_argument("--min-confidence", type=int, default=0,
                    help="only print readings at or above this confidence")
    args = ap.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", args.port))
    sock.settimeout(3.0)
    print(f"Listening for PPG data on UDP port {args.port}  (Ctrl+C to stop)")
    print(f"Logging to {args.csv}")

    last_seq = None
    with open(args.csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["pc_time", "esp_ms", "seq", "heart_rate", "confidence",
                    "oxygen", "status"])
        try:
            while True:
                try:
                    data, addr = sock.recvfrom(1024)
                except socket.timeout:
                    print("... no data (is the ESP32 on and sending to this PC?)")
                    continue

                if len(data) < SIZE or data[:4] != b"PPG0":
                    continue
                _, seq, esp_ms, hr, conf, spo2, status = struct.unpack(FMT, data[:SIZE])

                if last_seq is not None and seq != last_seq + 1:
                    print(f"  (lost {seq - last_seq - 1} packets)")
                last_seq = seq

                w.writerow([f"{time.time():.3f}", esp_ms, seq, hr, conf, spo2, status])
                f.flush()

                if conf >= args.min_confidence:
                    print(f"{datetime.now():%H:%M:%S}  HR {hr:3d} BPM  "
                          f"conf {conf:3d}%  SpO2 {spo2:3d}%  [{STATUS.get(status, status)}]"
                          f"  from {addr[0]}")
        except KeyboardInterrupt:
            print("\nStopped.")


if __name__ == "__main__":
    main()