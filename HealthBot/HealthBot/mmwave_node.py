#!/usr/bin/env python3
"""ROS node for the Seeed MR60BHA2 60GHz mmWave kit (USB serial plugged onto the Pi).

Reads the ESPHome log lines the kit prints over USB (same parsing as
mmwave/read_mmwave.py) and publishes each reading as it arrives:

    /mmwave/heart_rate   std_msgs/Float32   bpm
    /mmwave/breath_rate  std_msgs/Float32   breaths per minute
    /mmwave/distance     std_msgs/Float32   as the sensor reports it
    /mmwave/people       std_msgs/Int32     number of targets
    /mmwave/presence     std_msgs/Bool      someone in front of the sensor

    ros2 run HealthBot mmwave
    ros2 run HealthBot mmwave --ros-args -p port:=/dev/ttyACM1
"""
import glob
import re

import rclpy
from rclpy.node import Node
import serial
from std_msgs.msg import Bool, Float32, Int32

# --- Topics ---
TOPICS = {
    'heart': ('/mmwave/heart_rate', Float32),
    'breath': ('/mmwave/breath_rate', Float32),
    'distance': ('/mmwave/distance', Float32),
    'people': ('/mmwave/people', Int32),
    'presence': ('/mmwave/presence', Bool),
}

# 'Name': Sending state 72.0  (sensors)   /   'Name': New state is ON  (binary sensors)
STATE = re.compile(r"'([^']+)': (?:Sending state|New state is) (\S+)")
ANSI = re.compile(r'\x1b\[[0-9;]*m')    # ESPHome colours its log lines

# Which reading a sensor name belongs to (names come from Seeed's ESPHome config, matched loosely)
KEYS = [('heart', 'heart'), ('respir', 'breath'), ('breath', 'breath'),
        ('distance', 'distance'), ('target', 'people'), ('person', 'presence'),
        ('presence', 'presence')]


def key_for(name: str):
    """Return the reading a sensor name belongs to, or None."""
    lower = name.lower()
    for word, key in KEYS:
        if word in lower:
            return key
    return None


def find_port() -> str:
    """Return the first USB serial port to find the mmwave"""
    ports = sorted(glob.glob('/dev/ttyACM*'))
    if not ports:
        raise RuntimeError('No mmWave port found. Plug the XIAO\'s USB-C into the Pi '
                           'and check `ls /dev/ttyACM*`.')
    return ports[0]


class MmWave(Node):
    """Publish mmWave readings from the serial port to the /mmwave/* topics."""

    def __init__(self):
        """Open the serial port, make the publishers, start the read timer."""
        super().__init__('mmwave')

        port = self.declare_parameter('port', '').value or find_port()
        baud = self.declare_parameter('baud', 115200).value

        self.ser = serial.Serial()
        self.ser.port, self.ser.baudrate, self.ser.timeout = port, baud, 0  # never block
        self.ser.dtr = self.ser.rts = False  # toggling these on open can reset the ESP32
        self.ser.open()
        self.get_logger().info(f'reading {port} at {baud} baud')

        # initializing all the pubs
        self.pubs = {key: self.create_publisher(msg, topic, 10)
                     for key, (topic, msg) in TOPICS.items()}
        self.buf = b''
        self.create_timer(0.05, self.read)

    def read(self):
        """Read whatever the sensor has sent and publish each complete reading."""
        self.buf += self.ser.read(self.ser.in_waiting)
        *lines, self.buf = self.buf.split(b'\n')
        for raw in lines:
            line = ANSI.sub('', raw.decode(errors='replace')).strip()
            m = STATE.search(line)
            if not m:
                continue
            name, value = m.groups()
            key = key_for(name)
            if key:
                self.get_logger().info(f'{key}={value}  ({name})')
                self.publish(key, value)

    def process(self, key: str, value: str) -> str:
        """Process the reading"""
        # TODO: filtering / smoothing / outlier rejection goes here
        return value

    def publish(self, key: str, value: str):
        """Convert a reading to its message type and publish it."""
        value = self.process(key, value)
        msg_type = TOPICS[key][1]
        try:
            if msg_type is Bool:
                msg = Bool(data=value.upper() in ('ON', 'TRUE', '1'))
            elif msg_type is Int32:
                msg = Int32(data=int(float(value)))
            else:
                msg = Float32(data=float(value))
        except ValueError:
            self.get_logger().warn(f'could not parse {key}={value!r}')
            return
        self.pubs[key].publish(msg)

    def destroy_node(self):
        """Close the serial port with the node."""
        self.ser.close()
        super().destroy_node()


def main():
    """Run the mmWave node."""
    rclpy.init()
    node = MmWave()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
