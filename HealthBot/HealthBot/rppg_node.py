#!/usr/bin/env python3
"""ROS node for camera heart rate (rPPG): /camera/face -> mean colour -> POS -> BPM.

Same pipeline as rPPg/live_hr_pi.py: keep the mean colour of the face crop (the
camera node finds the face) for the last WINDOW_SEC, and once there are ~6 s of it,
estimate the BPM once a second with POS (Wang et al. 2017) and an FFT peak.

    /rppg/heart_rate   std_msgs/Float32   bpm, once a second while a face is seen

    ros2 run HealthBot camera     # publishes the face crops
    ros2 run HealthBot rppg
"""
import math
from collections import deque

from cv_bridge import CvBridge
import cv2
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from scipy.signal import butter, filtfilt
from sensor_msgs.msg import Image
from std_msgs.msg import Float32

# --- Topics ---
FACE_TOPIC = '/camera/face'
HEART_TOPIC = '/rppg/heart_rate'

# --- Constants (as in rPPg/live_hr_pi.py) ---
WINDOW_SEC = 10          # how much history each estimate uses
MIN_SEC = 6              # history needed before the first estimate
LOW, HIGH = 0.7, 3.0     # 42-180 BPM
GAP_SEC = 1.0            # no face crop for this long -> start the window again


def detrend(x, lam: float = 100):
    """Remove slow drift (smoothness-priors detrending, as rPPg/unsupervised_methods/utils.py)."""
    n = len(x)
    d = np.diff(np.eye(n), 2, axis=0)  # second-difference matrix, (n-2) x n
    return x - np.linalg.solve(np.eye(n) + lam ** 2 * d.T @ d, x)


def pos(rgb, fs: float):
    """Return the pulse signal from an (N, 3) array of mean R, G, B per frame (rPPg/ POS_WANG)."""
    n = len(rgb)
    win = math.ceil(1.6 * fs)
    h_sum = np.zeros(n)
    proj = np.array([[0, 1, -1], [-2, 1, 1]])
    for m in range(n - win):
        c = rgb[m:m + win] / rgb[m:m + win].mean(axis=0)
        s = proj @ c.T
        h = s[0] + (np.std(s[0]) / np.std(s[1])) * s[1]
        h_sum[m:m + win] += h - h.mean()
    bvp = detrend(h_sum)
    b, a = butter(1, [0.75 / fs * 2, 3 / fs * 2], btype='bandpass')
    return filtfilt(b, a, bvp)


def estimate_bpm(rgb, fs: float) -> float:
    """Return the BPM at the strongest frequency of the pulse signal between LOW and HIGH Hz."""
    bvp = pos(rgb, fs)
    b, a = butter(2, [LOW / (fs / 2), HIGH / (fs / 2)], btype='band')
    bvp = filtfilt(b, a, bvp)
    nfft = 8192
    spec = np.abs(np.fft.rfft(bvp * np.hanning(len(bvp)), n=nfft))
    freqs = np.fft.rfftfreq(nfft, d=1 / fs)
    mask = (freqs >= LOW) & (freqs <= HIGH)
    return 60 * freqs[mask][np.argmax(spec[mask])]


class Rppg(Node):
    """Estimate heart rate from the camera frames and publish it on /rppg/heart_rate."""

    def __init__(self):
        """Subscribe to the face crops and make the publisher."""
        super().__init__('rppg')
        self.bridge = CvBridge()

        self.colors = deque()    # mean R, G, B of the face crop per frame
        self.times = deque()     # frame timestamps (s)
        self.last_est = 0.0

        self.pub = self.create_publisher(Float32, HEART_TOPIC, 10)
        self.create_subscription(Image, FACE_TOPIC, self.on_face, qos_profile_sensor_data)

    def on_face(self, msg: Image):
        """Add one frame's face colour and publish a new BPM once a second."""
        crop = self.bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8')
        now = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9

        if self.times and now - self.times[-1] > GAP_SEC:  # face was lost: old colours don't fit
            self.colors.clear()
            self.times.clear()
        b, g, r, _ = cv2.mean(crop)
        self.colors.append((r, g, b))
        self.times.append(now)

        while self.times and now - self.times[0] > WINDOW_SEC:
            self.colors.popleft()
            self.times.popleft()

        span = self.times[-1] - self.times[0] if len(self.times) > 1 else 0
        if span >= MIN_SEC and now - self.last_est >= 1.0:
            fs = (len(self.times) - 1) / span  # actual measured frame rate
            try:
                bpm = estimate_bpm(np.array(self.colors), fs)
            except (ValueError, np.linalg.LinAlgError) as e:
                self.get_logger().warn(f'rPPG estimate failed: {e}')
            else:
                self.pub.publish(Float32(data=float(bpm)))
            self.last_est = now


def main():
    """Run the rPPG node."""
    rclpy.init()
    node = Rppg()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
