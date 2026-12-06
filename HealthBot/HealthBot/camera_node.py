#!/usr/bin/env python3
"""ROS node for the Pi camera: publish the frames and the face found in them.

Only one process can open the Pi camera, so this node owns it. It also finds the
face (OpenCV Haar cascade, as in rPPg/ and emotion/) so the rppg and emotion nodes
only get the face crop.

    /camera/image_raw       sensor_msgs/Image   bgr8, every frame, stamped at capture
    /camera/face            sensor_msgs/Image   bgr8, the face box enlarged 1.5x (as the
                                                rPPG toolbox does), only frames with a face
    /camera/face_detected   std_msgs/Bool       every frame: is there a face

    ros2 run HealthBot camera
    ros2 run HealthBot camera --ros-args -p width:=640 -p height:=480 -p fps:=30

Picamera2 only works with the Pi's system Python:
    sudo apt install -y python3-picamera2 python3-opencv opencv-data
"""
import os

from cv_bridge import CvBridge
import cv2
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image
from std_msgs.msg import Bool

# --- Topics ---
IMAGE_TOPIC = '/camera/image_raw'
FACE_TOPIC = '/camera/face'
DETECTED_TOPIC = '/camera/face_detected'

# --- Face finding ---
REDETECT_EVERY = 15      # frames between face searches (searching every frame slows the camera)
MISSES_TO_DROP = 2       # searches in a row without a face before the face counts as gone
BOX_SCALE = 1.5          # enlarge the face box by this much
CASCADE = 'haarcascade_frontalface_default.xml'
# pip's OpenCV ships cv2.data; apt's (python3-opencv) puts the file under /usr/share (opencv-data)
CASCADE_DIRS = [getattr(getattr(cv2, 'data', None), 'haarcascades', ''),
                '/usr/share/opencv4/haarcascades/', '/usr/share/opencv/haarcascades/']


def load_cascade(path: str = '') -> cv2.CascadeClassifier:
    """Load the face cascade from path, or from the first place OpenCV usually keeps it."""
    paths = [path] if path else [os.path.join(d, CASCADE) for d in CASCADE_DIRS if d]
    for p in paths:
        if os.path.isfile(p):
            return cv2.CascadeClassifier(p)
    raise RuntimeError(f'{CASCADE} not found in {paths}. Run `sudo apt install opencv-data` or '
                       'pass -p cascade:=<repo>/rPPg/dataset/' + CASCADE)


def biggest_face(cascade: cv2.CascadeClassifier, bgr):
    """Return the (x, y, w, h) box of the biggest face in a BGR image, or None."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    faces = cascade.detectMultiScale(gray, 1.1, 5, minSize=(100, 100))
    if not len(faces):
        return None
    return max(faces, key=lambda f: f[2] * f[3])


class Camera(Node):
    """Capture frames from the Pi camera and publish them and the face crop."""

    def __init__(self):
        """Start the camera at a fixed frame rate, load the face finder, make the publishers."""
        super().__init__('camera')
        from picamera2 import Picamera2  # here so the module imports without a Pi camera

        width = self.declare_parameter('width', 640).value
        height = self.declare_parameter('height', 480).value
        fps = self.declare_parameter('fps', 30).value
        self.cascade = load_cascade(self.declare_parameter('cascade', '').value)

        self.cam = Picamera2()
        frame_us = int(1e6 / fps)  # fixed frame rate: rPPG needs evenly spaced frames
        # "RGB888" arrays come out in B, G, R order, which is what OpenCV (bgr8) expects
        self.cam.configure(self.cam.create_video_configuration(
            main={'size': (width, height), 'format': 'RGB888'},
            controls={'FrameDurationLimits': (frame_us, frame_us)}))
        self.cam.start()
        self.get_logger().info(f'camera {width}x{height} at {fps} fps')

        self.bridge = CvBridge()
        self.image_pub = self.create_publisher(Image, IMAGE_TOPIC, qos_profile_sensor_data)
        self.face_pub = self.create_publisher(Image, FACE_TOPIC, qos_profile_sensor_data)
        self.detected_pub = self.create_publisher(Bool, DETECTED_TOPIC, 10)

        self.box = None     # last face box found
        self.misses = 0     # searches in a row without a face
        self.n = 0
        self.create_timer(1.0 / fps, self.capture)  # capture_array waits for the next frame

    def capture(self):
        """Grab the next frame, find the face, publish the frame, the crop and face_detected."""
        img = self.cam.capture_array('main')
        stamp = self.get_clock().now().to_msg()
        self.n += 1

        msg = self.bridge.cv2_to_imgmsg(img, encoding='bgr8')
        msg.header.stamp, msg.header.frame_id = stamp, 'camera'
        self.image_pub.publish(msg)

        if self.box is None or self.n % REDETECT_EVERY == 0:
            box = biggest_face(self.cascade, img)
            if box is not None:
                self.box, self.misses = box, 0
            else:
                self.misses += 1
                if self.misses >= MISSES_TO_DROP:  # keep the box through a single missed search
                    self.box = None

        crop = None
        if self.box is not None:
            x, y, w, h = self.box
            cx, cy, s = x + w // 2, y + h // 2, int(max(w, h) * BOX_SCALE)
            x0, y0 = max(cx - s // 2, 0), max(cy - s // 2, 0)
            crop = img[y0:y0 + s, x0:x0 + s]
        if crop is not None and crop.size:
            face = self.bridge.cv2_to_imgmsg(crop, encoding='bgr8')
            face.header.stamp, face.header.frame_id = stamp, 'camera'
            self.face_pub.publish(face)
        self.detected_pub.publish(Bool(data=crop is not None and crop.size > 0))

    def destroy_node(self):
        """Stop the camera with the node."""
        self.cam.stop()
        super().destroy_node()


def main():
    """Run the camera node."""
    rclpy.init()
    node = Camera()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
