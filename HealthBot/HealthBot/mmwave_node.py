#!/usr/bin/env python3
"""ROS node for the Seeed MR60BHA2 60GHz mmWave kit (USB serial plugged onto the Pi).

Reads the "key:value" lines printed by mmWave60GHz/mmWave_test60GHz_copy.ino
(e.g. "heart_rate:80.00") and publishes each reading as it arrives:

    /mmwave/heart_rate       std_msgs/Float32   bpm
    /mmwave/heart_rate_mean  std_msgs/Float32   running mean bpm since the XIAO booted
    /mmwave/breath_rate      std_msgs/Float32   breaths per minute
    /mmwave/distance         std_msgs/Float32   as the sensor reports it
    /mmwave/presence         std_msgs/Bool      someone in front of the sensor
    /mmwave/total_phase      std_msgs/Float32   raw chest-motion waveform
    /mmwave/breath_phase     std_msgs/Float32   breathing waveform (shape, not a rate)
    /mmwave/heart_phase      std_msgs/Float32   heartbeat waveform (shape, not a rate)

    ros2 run HealthBot mmwave
    ros2 run HealthBot mmwave --ros-args -p port:=/dev/ttyACM1
"""
import glob

import rclpy
from rclpy.node import Node
import serial
from std_msgs.msg import Bool, Float32

# --- Topics: sketch key -> (topic, message type) ---
TOPICS = {
    'heart_rate': ('/mmwave/heart_rate', Float32),
    'heart_rate_mean': ('/mmwave/heart_rate_mean', Float32),
    'breath_rate': ('/mmwave/breath_rate', Float32),
    'distance': ('/mmwave/distance', Float32),
    'presence': ('/mmwave/presence', Bool),
    'total_phase': ('/mmwave/total_phase', Float32),
    'breath_phase': ('/mmwave/breath_phase', Float32),
    'heart_phase': ('/mmwave/heart_phase', Float32),
}

# Waveforms arrive ~10 times a second, so they are only logged at debug level
WAVEFORMS = {'total_phase', 'breath_phase', 'heart_phase'}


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
            key, _, value = raw.decode(errors='replace').strip().partition(':')
            if key not in TOPICS:  # boot messages and anything else the XIAO prints
                continue
            if key in WAVEFORMS:
                self.get_logger().debug(f'{key}={value}')
            # else:
            #     self.get_logger().info(f'{key}={value}')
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
                msg = Bool(data=value.strip() == '1')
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
