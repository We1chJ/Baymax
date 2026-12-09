#!/usr/bin/env python3
"""
ROS node for the ESP32 on its USB cable: PPG sensor, microphone and speaker.

The ESP32 (esp32_mic_stream.ino) sends mic audio, PPG readings and log text over USB
serial, and plays speaker audio sent back the same way. This node is the only program
that opens that serial port.

Publishes:
    ppg/heart_rate   std_msgs/Float32         BPM, only with a finger and confidence >= min_confidence
    ppg/spo2         std_msgs/Float32         SpO2 %, same conditions (and > 0)
    ppg/confidence   std_msgs/UInt8           %, same conditions
    ppg/finger       std_msgs/Bool            every reading (4 per second)
    /microphone      std_msgs/Int16MultiArray 16 kHz mono samples, 320 per message (20 ms)
Subscribes:
    /speaker         std_msgs/Int16MultiArray 16 kHz mono samples, any length: played in order

    ros2 run HealthBot esp32
    ros2 run HealthBot esp32 --ros-args -p port:=/dev/serial/by-id/usb-Espressif_... -p csv:=ppg_log.csv

With no port set, it uses the first /dev/ttyACM* port that sends valid ESP32 frames.
"""
import array
import csv
import glob
import queue
import struct
import threading
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
import serial
from std_msgs.msg import Bool, Float32, Int16MultiArray, UInt8

# Serial frame, both directions (must match esp32_mic_stream.ino):
#   0xA5 0x5A | payload length (uint16 LE) | payload | XOR of payload bytes
# Payload tags: "AUD0" mic audio, "PPG0" PPG reading, "LOG0" log text (ESP32 -> Pi),
#               "SPK0" speaker audio (Pi -> ESP32).
SYNC = b'\xA5\x5A'
MAX_PAYLOAD = 1024          # the ESP32 drops larger frames
PPG_FMT = '<4sIIHBHB'       # PpgPacket: magic, seq, esp_ms, heartRate, confidence, oxygen, status
PPG_SIZE = struct.calcsize(PPG_FMT)  # 18

SAMPLE_RATE = 16000         # must match SAMPLE_RATE in esp32_mic_stream.ino
MIC_CHUNK = 320             # samples per /microphone message (20 ms)
SPK_CHUNK = 320             # samples per speaker frame sent to the ESP32 (20 ms)
SPK_LEAD = 0.1              # s of speaker audio sent ahead of real time, so the ESP32 never runs dry
SPK_JAMMED_WRITES = 3       # this many speaker writes in a row timing out = the ESP32's USB input is stuck
AUD_HEADER = 12             # AudioPacket header: magic, seq, sampleRate, numSamples
FINGER = 3                  # PPG status: finger detected
VOICE_TOPIC = '/microphone'
SPEAKER_TOPIC = '/speaker'


def xor(data: bytes) -> int:
    """XOR of all bytes: the frame checksum."""
    checksum = 0
    for b in data:
        checksum ^= b
    return checksum


def make_frame(payload: bytes) -> bytes:
    """Wrap a payload in sync bytes, length and checksum."""
    return SYNC + struct.pack('<H', len(payload)) + payload + bytes([xor(payload)])


class FrameReader:
    """Turns the raw serial byte stream into payloads, skipping garbage (e.g. boot text)."""

    def __init__(self):
        self.buf = bytearray()

    def feed(self, data: bytes):
        """Add received bytes and yield every complete, valid payload."""
        self.buf += data
        while True:
            start = self.buf.find(SYNC)
            if start < 0:
                del self.buf[:-1]              # keep a possible half sync byte
                return
            del self.buf[:start]
            if len(self.buf) < 4:
                return
            length = struct.unpack_from('<H', self.buf, 2)[0]
            if length == 0 or length > MAX_PAYLOAD:
                del self.buf[:1]               # not a real frame: look for the next sync
                continue
            if len(self.buf) < 4 + length + 1:
                return                         # wait for the rest
            payload = bytes(self.buf[4:4 + length])
            if xor(payload) != self.buf[4 + length]:
                del self.buf[:1]
                continue
            del self.buf[:4 + length + 1]
            yield payload


def open_serial(port: str) -> serial.Serial:
    """Open a port without toggling DTR/RTS, which can reset an ESP32."""
    ser = serial.Serial()
    ser.port, ser.baudrate = port, 115200  # baud is ignored on native USB
    ser.timeout, ser.write_timeout = 0.1, 0.5
    ser.dtr = ser.rts = False
    ser.open()
    return ser


class Esp32Node(Node):
    """Moves PPG, mic and speaker data between the ESP32's serial port and ROS topics."""

    def __init__(self):
        super().__init__('esp32')
        self.port = self.declare_parameter('port', '').value
        self.declare_parameter('min_confidence', 50)
        csv_path = self.declare_parameter('csv', '').value  # optional PPG log file

        self.hr_pub = self.create_publisher(Float32, 'ppg/heart_rate', 10)
        self.spo2_pub = self.create_publisher(Float32, 'ppg/spo2', 10)
        self.conf_pub = self.create_publisher(UInt8, 'ppg/confidence', 10)
        self.finger_pub = self.create_publisher(Bool, 'ppg/finger', 10)
        self.mic_pub = self.create_publisher(Int16MultiArray, VOICE_TOPIC, 50)
        self.create_subscription(Int16MultiArray, SPEAKER_TOPIC, self.on_speaker, 50)

        self.csv = None
        if csv_path:
            f = open(csv_path, 'w', newline='')
            self.csv = (f, csv.writer(f))
            self.csv[1].writerow(['pc_time', 'esp_ms', 'seq', 'heart_rate',
                                  'confidence', 'oxygen', 'status'])

        self.ser = None
        self.last_rx = 0.0
        self.mic_buf = array.array('h')
        self.spk_queue = queue.Queue()  # speaker chunks waiting to be sent, oldest first

        threading.Thread(target=self.read_serial, daemon=True).start()
        threading.Thread(target=self.play_speaker, daemon=True).start()
        self.create_timer(5.0, self.watchdog)

    # --- serial connection ---

    def connect(self):
        """Open the configured port, or find the one the ESP32 is on. None if not found."""
        if self.port:
            try:
                return open_serial(self.port)
            except serial.SerialException as e:
                self.get_logger().warn(f'cannot open {self.port}: {e}', throttle_duration_sec=10.0)
                return None
        for port in sorted(glob.glob('/dev/ttyACM*')):
            try:
                ser = open_serial(port)
            except serial.SerialException:
                continue
            reader = FrameReader()
            end = time.monotonic() + 1.5
            try:
                while time.monotonic() < end:
                    if any(True for _ in reader.feed(ser.read(256))):
                        self.get_logger().info(f'ESP32 found on {port}')
                        return ser
            except (serial.SerialException, OSError):
                pass     # port vanished or another node is reading it (e.g. mmwave)
            ser.close()  # not the ESP32 (e.g. the mmWave board)
        self.get_logger().warn('ESP32 not found on any /dev/ttyACM* port - is it plugged in?',
                               throttle_duration_sec=10.0)
        return None

    def read_serial(self):
        """Background thread: read ESP32 frames and handle them, reconnecting if unplugged."""
        reader = FrameReader()
        while rclpy.ok():
            if self.ser is None:
                self.ser = self.connect()
                if self.ser is None:
                    time.sleep(2.0)
                    continue
                reader = FrameReader()
                self.last_rx = time.time()
            try:
                data = self.ser.read(self.ser.in_waiting or 1)
            except (serial.SerialException, OSError) as e:
                self.get_logger().warn(f'ESP32 disconnected ({e}), reconnecting...')
                self.ser.close()
                self.ser = None
                continue
            for payload in reader.feed(data):
                self.last_rx = time.time()
                tag = payload[:4]
                if tag == b'AUD0' and len(payload) >= AUD_HEADER:
                    self.on_mic(payload)
                elif tag == b'PPG0' and len(payload) >= PPG_SIZE:
                    self.on_ppg(payload)
                elif tag == b'LOG0':
                    self.get_logger().info('ESP32: ' + payload[4:].decode(errors='replace'))

    def watchdog(self):
        """Warn if the ESP32 is connected but silent."""
        if self.ser is not None and time.time() - self.last_rx > 5.0:
            self.get_logger().warn('no data from the ESP32 for 5 s', throttle_duration_sec=10.0)

    # --- ESP32 -> ROS ---

    def on_mic(self, payload: bytes):
        """Collect mic samples and publish them MIC_CHUNK at a time on /microphone."""
        n = struct.unpack_from('<H', payload, 10)[0]  # numSamples
        self.mic_buf.frombytes(payload[AUD_HEADER:AUD_HEADER + 2 * n])
        while len(self.mic_buf) >= MIC_CHUNK:
            msg = Int16MultiArray()
            msg.data = self.mic_buf[:MIC_CHUNK]
            self.mic_pub.publish(msg)
            del self.mic_buf[:MIC_CHUNK]

    def on_ppg(self, payload: bytes):
        """Publish one PPG reading (same topics and rules as the old ppg_node)."""
        _, seq, esp_ms, hr, conf, spo2, status = struct.unpack(PPG_FMT, payload[:PPG_SIZE])
        if self.csv:
            self.csv[1].writerow([f'{time.time():.3f}', esp_ms, seq, hr, conf, spo2, status])
            self.csv[0].flush()

        finger = status == FINGER
        self.finger_pub.publish(Bool(data=finger))
        min_conf = self.get_parameter('min_confidence').value
        if finger and conf >= min_conf and hr > 0:
            self.hr_pub.publish(Float32(data=float(hr)))
            self.conf_pub.publish(UInt8(data=conf))
            if spo2 > 0:
                self.spo2_pub.publish(Float32(data=float(spo2)))

    # --- ROS -> ESP32 ---

    def on_speaker(self, msg: Int16MultiArray):
        """Queue audio from /speaker, in SPK_CHUNK pieces, for play_speaker()."""
        samples = array.array('h', msg.data)
        for i in range(0, len(samples), SPK_CHUNK):
            self.spk_queue.put(samples[i:i + SPK_CHUNK].tobytes())

    def play_speaker(self):
        """Background thread: send queued speaker audio to the ESP32 at real-time speed."""
        due = 0.0  # time.monotonic() when the next chunk starts playing
        timeouts = 0  # speaker writes in a row that timed out
        while True:
            chunk = self.spk_queue.get()
            now = time.monotonic()
            due = max(due, now)                     # was idle: restart the clock
            time.sleep(max(0.0, due - SPK_LEAD - now))
            due += len(chunk) / 2 / SAMPLE_RATE
            ser = self.ser
            if ser is None:
                continue                            # ESP32 not connected: drop the audio
            try:
                ser.write(make_frame(b'SPK0' + chunk))
                timeouts = 0
            except serial.SerialTimeoutException:
                # the ESP32 sends but won't take data: seen after it got audio while rebooting
                timeouts += 1
                if timeouts == SPK_JAMMED_WRITES:
                    self.get_logger().error(
                        'ESP32 is not taking speaker audio (writes time out): '
                        'unplug and replug the ESP32 USB cable')
            except (serial.SerialException, OSError):
                pass                                # read_serial notices and reconnects


def main():
    rclpy.init()
    node = Esp32Node()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass  # Ctrl+C or kill: rclpy may already have shut down
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
