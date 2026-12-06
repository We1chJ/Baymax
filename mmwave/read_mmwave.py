#!/usr/bin/env python3
"""Read the Seeed MR60BHA2 60GHz mmWave kit over USB (plug into the XIAO's USB-C port).

The kit's stock firmware is ESPHome. Over USB it prints log lines such as
    [D][sensor:094]: 'Real-time heart rate': Sending state 72.00000 bpm ...
This script picks the readings out of those lines and prints one status line per second:
    presence, people, distance, heart rate, breath rate.

    python3 mmwave/read_mmwave.py             # finds /dev/ttyACM0 (Pi) or /dev/cu.usbmodem* (Mac)
    python3 mmwave/read_mmwave.py --raw       # also print every line the sensor sends
    python3 mmwave/read_mmwave.py --port /dev/ttyACM1
Ctrl+C to quit.
"""
import argparse
import glob
import re
import sys
import time

import serial

# 'Name': Sending state 72.0  (sensors)   /   'Name': New state is ON  (binary sensors, newer ESPHome)
STATE = re.compile(r"'([^']+)': (?:Sending state|New state is) (\S+)")
ANSI = re.compile(r"\x1b\[[0-9;]*m")    # ESPHome colours its log lines

# Which reading a sensor name belongs to (names come from Seeed's ESPHome config, matched loosely).
KEYS = [("heart", "heart"), ("respir", "breath"), ("breath", "breath"),
        ("distance", "distance"), ("target", "people"), ("person", "presence"), ("presence", "presence")]


def find_port():
    ports = sorted(glob.glob("/dev/ttyACM*") + glob.glob("/dev/cu.usbmodem*"))
    if not ports:
        sys.exit("No sensor port found. Plug the XIAO's USB-C (not the radar board's) into this "
                 "computer with a data cable, then check `ls /dev/ttyACM*` (Pi) or `ls /dev/cu.usbmodem*` (Mac).")
    return ports[0]


def key_for(name):
    lower = name.lower()
    for word, key in KEYS:
        if word in lower:
            return key
    return None


def fmt(value):
    try:
        return f"{float(value):g}"   # 72.00000 -> 72, 0.82000 -> 0.82
    except ValueError:
        return value                 # ON / OFF


def main():
    p = argparse.ArgumentParser(description="Read the MR60BHA2 mmWave kit over USB")
    p.add_argument("--port", help="serial port (default: auto)")
    p.add_argument("--baud", type=int, default=115200)
    p.add_argument("--raw", action="store_true", help="print every line from the sensor")
    args = p.parse_args()

    port = args.port or find_port()
    ser = serial.Serial()
    ser.port, ser.baudrate, ser.timeout = port, args.baud, 0.2
    ser.dtr = ser.rts = False    # don't toggle these on open: on an ESP32 they can reset the board
    ser.open()
    print(f"reading {port} at {args.baud} baud (Ctrl+C to quit)", flush=True)

    values = {}                  # latest reading per key
    unknown = set()              # sensor names we saw but don't map, shown once
    start = last_print = time.monotonic()
    got_any = False
    buf = b""
    try:
        while True:
            buf += ser.read(ser.in_waiting or 1)
            *lines, buf = buf.split(b"\n")
            for raw in lines:
                line = ANSI.sub("", raw.decode(errors="replace")).strip()
                if args.raw and line:
                    print(f"  | {line}", flush=True)
                m = STATE.search(line)
                if not m:
                    continue
                name, value = m.groups()
                key = key_for(name)
                if key:
                    values[key] = fmt(value)
                    got_any = True
                elif name not in unknown:
                    unknown.add(name)
                    print(f"(unmapped reading: '{name}' = {fmt(value)})", flush=True)

            now = time.monotonic()
            if now - last_print >= 1.0:
                last_print = now
                if got_any:
                    v = values.get
                    print(f"[{time.strftime('%H:%M:%S')}] presence={v('presence', '-'):>3}  "
                          f"people={v('people', '-'):>3}  distance={v('distance', '-'):>8}  "
                          f"heart={v('heart', '-'):>8}  breath={v('breath', '-'):>8}", flush=True)
                elif now - start > 15 and int(now - start) % 15 == 0:
                    print("No readings yet. Run with --raw to see what the sensor sends. If there are "
                          "no 'Sending state' lines, the firmware isn't logging readings over USB and "
                          "the XIAO needs a USB sketch instead.", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        ser.close()


if __name__ == "__main__":
    main()
