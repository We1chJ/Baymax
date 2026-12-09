#!/usr/bin/env python3
"""ROS node for Baymax's face on the LCD: forward /face/* topics to the running face.

The face itself is drawn by run.py (baymax.service on the Pi), which takes text
commands over UDP on 127.0.0.1:5010. This node turns topics into those commands,
so FSM decides what to show and never touches the screen.

    /face/state        std_msgs/String   idle, thinking, wink, wide, notify, exclaim, sleep, ...
    /face/expression   std_msgs/String   happy, sad, attentive, curious, ... or none
                                         (expressions only show in idle, so this switches to idle)

    ros2 run HealthBot face
    ros2 topic pub --once /face/expression std_msgs/String "data: happy"
"""
import socket

import rclpy
from rclpy.node import Node
from std_msgs.msg import String

# --- Topics ---
STATE_TOPIC = '/face/state'
EXPRESSION_TOPIC = '/face/expression'

# --- Names the face knows (from baymax/face.py STATES and EXPRESSIONS; keep in step) ---
STATES = ['idle', 'thinking', 'wink', 'wide', 'alert', 'notify', 'exclaim', 'sleep', 'egg', 'hexagon',
          'play', 'orbit', 'burst', 'comet', 'swirl']
EXPRESSION_STATES = ('idle', 'swirl')  # the face states that show the chosen expression
EXPRESSIONS = ['neutral', 'attentive', 'surprised', 'excited', 'happy', 'laughing', 'angry',
               'sad', 'scared', 'suspicious', 'confused', 'curious', 'proud', 'shy',
               'unimpressed', 'sleepy', 'none']


class Face(Node):
    """Send face states and expressions from the /face/* topics to the face's UDP port."""

    def __init__(self):
        """Open the UDP socket and subscribe to the face topics."""
        super().__init__('face')
        self.addr = ('127.0.0.1', self.declare_parameter('port', 5010).value)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.state = None  # last state sent (None until the first one)

        self.create_subscription(String, STATE_TOPIC, self.on_state, 10)
        self.create_subscription(String, EXPRESSION_TOPIC, self.on_expression, 10)
        self.get_logger().info(f'sending face commands to {self.addr[0]}:{self.addr[1]}')

    def on_state(self, msg: String):
        """Switch the face to a new state."""
        state = msg.data.strip().lower()
        if state not in STATES:
            self.get_logger().warn(f'unknown face state {state!r}, expected one of {STATES}')
            return
        self.send(f'state {state}')
        self.state = state

    def on_expression(self, msg: String):
        """Show an expression, switching to idle first unless the state already shows expressions."""
        expression = msg.data.strip().lower()
        if expression not in EXPRESSIONS:
            self.get_logger().warn(f'unknown expression {expression!r}, '
                                   f'expected one of {EXPRESSIONS}')
            return
        if self.state not in EXPRESSION_STATES:
            self.send('state idle')
            self.state = 'idle'
        self.send(f'expression {expression}')

    def send(self, text: str):
        """Send one command to the face (UDP, so nothing happens if the face isn't running)."""
        self.sock.sendto(text.encode(), self.addr)

    def destroy_node(self):
        """Close the socket with the node."""
        self.sock.close()
        super().destroy_node()


def main():
    """Run the face node."""
    rclpy.init()
    node = Face()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
