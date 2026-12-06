#!/usr/bin/env python3
"""ROS node for mood from the camera: /camera/face -> HSEmotion -> mood.

Same pipeline as emotion/live_emotion_pi.py: HSEmotion scores 8 emotions on the
face (the camera node finds it), the scores are averaged over SMOOTH_SEC, grouped
into moods, and the mood only changes when it is clearly ahead and the old one was
held for HOLD_SEC. No face for AWAY_SEC (from /camera/face_detected) -> "away".

    /emotion/mood   std_msgs/String   happy, calm, surprised, down, upset or away
                                      (every frame once a mood is known)

    ros2 run HealthBot camera     # publishes the face crops
    ros2 run HealthBot emotion

HSEmotion is pip-only; install it for the Python ROS runs with (see emotion/live_emotion_pi.py):
    pip install onnxruntime onnx && pip install --no-deps hsemotion-onnx
The model (~16 MB) downloads to ~/.hsemotion on the first run.
"""
from collections import deque
import urllib.request  # noqa: F401  hsemotion_onnx calls urllib.request but only imports urllib

from cv_bridge import CvBridge
import cv2
from hsemotion_onnx.facial_emotions import HSEmotionRecognizer
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data, QoSProfile
from sensor_msgs.msg import Image
from std_msgs.msg import Bool, String

# --- Topics ---
FACE_TOPIC = '/camera/face'
DETECTED_TOPIC = '/camera/face_detected'
MOOD_TOPIC = '/emotion/mood'

# --- Constants (as in emotion/live_emotion.py) ---
MODEL = 'enet_b0_8_best_vgaf'
SMOOTH_SEC = 2.0      # average scores over this long
MIN_SCORE = 0.5       # a mood needs at least this much of the averaged score...
HOLD_SEC = 3.0        # ...and the current mood is kept at least this long
AWAY_SEC = 10.0       # no face for this long -> "away"
BOX_SCALE = 1.5       # the camera node enlarges the face box by this much; cut it back

# HSEmotion's 8 emotions grouped into moods
MOODS = {
    'happy': ['Happiness'],
    'calm': ['Neutral'],
    'surprised': ['Surprise'],
    'down': ['Sadness', 'Fear'],
    'upset': ['Anger', 'Disgust', 'Contempt'],
}


def stamp_sec(msg) -> float:
    """Return a message's header stamp in seconds."""
    return msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9


class Emotion(Node):
    """Guess the user's mood from the face crops and publish it on /emotion/mood."""

    def __init__(self):
        """Load the emotion model, subscribe to the camera's face topics, make the publisher."""
        super().__init__('emotion')
        self.fer = HSEmotionRecognizer(model_name=MODEL)
        self.labels = [self.fer.idx_to_class[i] for i in range(len(self.fer.idx_to_class))]
        self.bridge = CvBridge()

        self.history = deque()  # (time, scores) for the last SMOOTH_SEC
        self.mood, self.mood_since = None, 0.0
        self.last_face = None   # time of the last face (None until the first face_detected)

        self.mood_pub = self.create_publisher(String, MOOD_TOPIC, 10)
        # depth 1: the model is slower than the camera, so always score the newest face
        qos = QoSProfile(depth=1, reliability=qos_profile_sensor_data.reliability,
                         durability=qos_profile_sensor_data.durability)
        self.create_subscription(Image, FACE_TOPIC, self.on_face, qos)
        self.create_subscription(Bool, DETECTED_TOPIC, self.on_detected, 10)

    def on_face(self, msg: Image):
        """Score one face crop and switch mood if a new one is clearly ahead."""
        crop = self.bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8')
        now = stamp_sec(msg)

        # the crop is the face box enlarged BOX_SCALE, so the face is its centre
        h, w = crop.shape[:2]
        side = int(min(h, w) / BOX_SCALE)
        y0, x0 = (h - side) // 2, (w - side) // 2
        face = cv2.cvtColor(crop[y0:y0 + side, x0:x0 + side], cv2.COLOR_BGR2RGB)  # HSEmotion: RGB
        _, scores = self.fer.predict_emotions(face, logits=False)
        self.history.append((now, scores))

        while self.history and now - self.history[0][0] > SMOOTH_SEC:
            self.history.popleft()

        avg = np.mean([s for _, s in self.history], axis=0)
        mood_scores = {m: sum(avg[self.labels.index(e)] for e in es) for m, es in MOODS.items()}
        best = max(mood_scores, key=mood_scores.get)
        if (best != self.mood and mood_scores[best] >= MIN_SCORE
                and (self.mood in (None, 'away') or now - self.mood_since >= HOLD_SEC)):
            self.set_mood(best, now)

    def on_detected(self, msg: Bool):
        """Track how long there has been no face, go "away" after AWAY_SEC, publish the mood."""
        now = self.get_clock().now().nanoseconds * 1e-9
        if msg.data or self.last_face is None:
            self.last_face = now
        elif now - self.last_face >= AWAY_SEC and self.mood != 'away':
            self.set_mood('away', now)

        if self.mood:
            self.mood_pub.publish(String(data=self.mood))

    def set_mood(self, new: str, now: float):
        """Switch to a new mood and log the change."""
        self.get_logger().info(f'mood: {self.mood or "-"} -> {new}')
        self.mood, self.mood_since = new, now


def main():
    """Run the emotion node."""
    rclpy.init()
    node = Emotion()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
