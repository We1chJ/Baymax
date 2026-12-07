"""Launch every HealthBot node.

    ros2 launch HealthBot healthbot.launch.py
"""
from launch import LaunchDescription
from launch_ros.actions import Node

NODES = ['camera', 'rppg', 'emotion', 'mmwave', 'ppg', 'face', 'FSM']


def generate_launch_description():
    """Start one of each node, printing their output to the terminal."""
    return LaunchDescription([
        Node(package='HealthBot', executable=name, output='screen', emulate_tty=True)
        for name in NODES
    ])
