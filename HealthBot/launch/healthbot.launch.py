"""Launch every HealthBot node, and the face on the LCD.

    ros2 launch HealthBot healthbot.launch.py

The face (baymax.service) starts with the launch and stops when it ends (Ctrl+C),
which gives the LCD back to the terminal. This needs the sudo rule from the README.
"""
import subprocess

from launch import LaunchDescription
from launch.actions import ExecuteProcess, OpaqueFunction, RegisterEventHandler
from launch.event_handlers import OnShutdown
from launch_ros.actions import Node

NODES = ['camera', 'rppg', 'emotion', 'mmwave', 'esp32', 'face', 'FSM']

# USB serial ports, from `ls -l /dev/serial/by-id/` on the Pi. '' = auto-detect, but with
# both boards plugged in, each node may probe the other's port, so they are pinned here.
PORTS = {
    'mmwave': '/dev/serial/by-id/usb-Espressif_USB_JTAG_serial_debug_unit_10:BD:A3:B0:66:E0-if00',
    'esp32': '/dev/serial/by-id/usb-Espressif_USB_JTAG_serial_debug_unit_1C:DB:D4:78:62:64-if00',
}

# -n: fail instead of asking for a password if the sudo rule is missing
FACE_SERVICE = ['sudo', '-n', '/usr/bin/systemctl']


def stop_face(context):
    """Stop the face so the LCD shows the terminal again."""
    subprocess.run(FACE_SERVICE + ['stop', 'baymax'])


def generate_launch_description():
    """Start the face and one of each node, printing their output to the terminal."""
    return LaunchDescription([
        ExecuteProcess(cmd=FACE_SERVICE + ['start', 'baymax'], output='screen'),
        RegisterEventHandler(OnShutdown(on_shutdown=[OpaqueFunction(function=stop_face)])),
    ] + [
        Node(package='HealthBot', executable=name, output='screen', emulate_tty=True,
             parameters=[{'port': PORTS[name]}] if PORTS.get(name) else [])
        for name in NODES
    ])
