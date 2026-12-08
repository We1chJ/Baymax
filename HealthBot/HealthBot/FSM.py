#!/usr/bin/env python3
"""Sleep — Always changes into Idle.

Navi/Baymax needs a button press to wake up.

Idle  — Listening

No action. Listening.
If no one for more than 30 minutes, then it will sleep
If it senses some stimulus (from our sensors), it will go into active

Active — Listening/Seeing/Waiting

Begin by saying “hello i am navi…”

Ask_mood — on [Nav/Baymax, log my mood] or

First time booting up Active since last
A screen will flash on the display to ask the user
what their mood score is from 1-10.

Talking

on “Navi/Baymax, Id like to talk…”
end on “Navi/Baymax, Shutdown”

Go back to active

Diagnosis — on “Navi/Baymax, check my vitals.”

Navi/Baymax says “This is a college student project
Biometric measurements and health insights may be inaccurate
Always consult a doctor if you have health concerns.”
Navi/Baymax will tell the user about their heart rate.
"""
import csv
import math
import os
import time

# Image
import cv2
from cv_bridge import CvBridge

# ROS
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image, LaserScan
from std_msgs.msg import Bool, Float32, String

# Libraries for RT Audio
import queue
import threading
import numpy as np
import webrtcvad
from faster_whisper import WhisperModel

# ESP32 mic + speaker helpers
try:
    from esp32_mic_receiver import Esp32Mic
    from esp32_speaker import Esp32Speaker

except ImportError:
    # this is for when it is ran as a ROS node
    from HealthBot.esp32_mic_receiver import Esp32Mic
    from HealthBot.esp32_speaker import Esp32Speaker

# --- Topics ---
IMAGE_TOPIC = '/camera/image_raw'
VOICE_TOPIC = '/microphone'
SPEAKER_TOPIC = '/speaker'
PPG_HR_TOPIC = 'ppg/heart_rate'   # published by ppg_node (std_msgs/Float32, BPM)
RPPG_HR_TOPIC = '/rppg/heart_rate'            # rppg_node (std_msgs/Float32, BPM)
MMWAVE_HR_TOPIC = '/mmwave/heart_rate'        # mmwave_node (std_msgs/Float32, BPM)
MMWAVE_PRESENCE_TOPIC = '/mmwave/presence'    # mmwave_node (std_msgs/Bool)
MMWAVE_DISTANCE_TOPIC = '/mmwave/distance'    # mmwave_node (std_msgs/Float32, cm)
FUSED_HR_TOPIC = '/fsm/fused_heart_rate'      # from this node (std_msgs/Float32, BPM), see ekf()
MOOD_TOPIC = '/emotion/mood'                  # emotion_node (std_msgs/String)
FACE_STATE_TOPIC = '/face/state'              # to face_node (std_msgs/String)
FACE_EXPRESSION_TOPIC = '/face/expression'    # to face_node (std_msgs/String)

# --- Paths/Ports ---

# --- Constants ---
TIMEOUT_UNTIL_SLEEP = 30*60  # 30 minutes
MAX_AGE = 3.0                # seconds before a sensor reading counts as stale

# --- Heart-rate fusion (see ekf) ---
# How many BPM each sensor is typically off: rough guesses, replace with measured errors
HR_SIGMA = {PPG_HR_TOPIC: 3.0, MMWAVE_HR_TOPIC: 7.0, RPPG_HR_TOPIC: 8.0}
HR_RANGE = (40, 180)         # BPM outside this is a bad reading
OUTLIER_BPM = 15             # with 3 readings, drop any this far from the middle one
MMWAVE_RANGE_CM = (40, 150)  # mmWave heart rate is only trusted at this distance (cm)

# FSM state -> (face state, expression or None) shown on the LCD; expressions only show in idle
FACES = {
    'Sleep': ('sleep', None),
    'Idle': ('idle', 'neutral'),
    'Active': ('idle', 'attentive'),
    'Ask_Mood': ('notify', None),
    'Talking': ('idle', 'happy'),
    'Diagnosis': ('thinking', None),
}

# --- Voice Parameters ---
SAMPLE_RATE = 16000
FRAME_DURATION_MS = 30
FRAME_SIZE = int(SAMPLE_RATE * FRAME_DURATION_MS / 1000)
VAD_MODE = 3
SILENCE_LIMIT_SEC = 0.5     # pause that ends a sentence
MIN_SPEECH_SEC = 0.1

# --- Voice commands: a waking word plus a phrase ---
WAKE_WORDS = ['baymax', 'bay max', 'navi', 'navy', 'babymax']  # Whisper often writes Navi as "Navy"

# TODO: look into an intelligent way to create commands
# This could be finding word similarity/intention similarity
COMMANDS = {
    'log my mood': 'Ask_Mood',
    'check my vitals': 'Diagnosis',
    'diagnose me': 'Diagnosis',
    'like to talk': 'Talking',
    'shutdown': 'Active',
    'shut down': 'Active',  # this ends the talking stage
    'terminate': 'Done'
}

# --- Avoid these words ---
AVOID_WORDS = ['Thank You.', 'Thanks for watching!', 'Thank you.', 'Cough',
               '.', 'You']
MOODS = []


class HealthBot(Node):
    """
    ROS node that runs.

    ....

    Attributes:
        meow
    """

    def __init__(self):
        """Set up subscribers and publisher, start the loop timer."""
        super().__init__('HealthBot')

        self.is_startup = True      # On startup
        self.state = 'Active'       # For debugging 'active';

        self.heartrate = -1         # Represents no heartrate yet logged

        # Setting up Voice models
        self.model = WhisperModel('base', device='cpu', compute_type='int8')

        # ESP32 mic and speaker: set up by listen_loop once the ESP32 is heard from,
        # so FSM runs (and reads the sensors) even with no mic connected
        self.mic = None
        self.speaker = None                           # for speak(), once Kokoro is added
        self.heard = queue.Queue()                    # sentences heard, oldest first
        threading.Thread(target=self.listen_loop, daemon=True).start()

        # Sensor topics: each callback stores the latest value and when it arrived
        self.latest = {}  # topic -> (value, time.time() it arrived)
        for topic, msg_type in [(PPG_HR_TOPIC, Float32), (RPPG_HR_TOPIC, Float32),
                                (MMWAVE_HR_TOPIC, Float32), (MMWAVE_PRESENCE_TOPIC, Bool),
                                (MMWAVE_DISTANCE_TOPIC, Float32), (MOOD_TOPIC, String)]:
            self.create_subscription(
                msg_type, topic,
                lambda msg, t=topic: self.latest.update({t: (msg.data, time.time())}), 10)

        # Face on the LCD (through face_node)
        self.face_state_pub = self.create_publisher(String, FACE_STATE_TOPIC, 10)
        self.face_expression_pub = self.create_publisher(String, FACE_EXPRESSION_TOPIC, 10)
        self.face_for = None        # FSM state the face was last set for

        # Fused heart rate, once a second (see ekf)
        self.fused_pub = self.create_publisher(Float32, FUSED_HR_TOPIC, 10)
        self.create_timer(1.0, self.publish_fused)

        # Setting up VADs
        self.stop = 0               # which stop we are at
        self.wait_start = time.time()
        self.frames = 0
        self.create_timer(0.1, self.loop)

    def fresh(self, topic: str, default, log: bool = True):
        """Return the latest value on a topic, or default if none arrived in the last MAX_AGE s."""
        value, when = self.latest.get(topic, (default, 0.0))
        value = value if time.time() - when <= MAX_AGE else default
        if log:
            self.get_logger().info(f'{topic}: {value}')
        return value

    def show_face(self):
        """Set the face on the LCD to the one for the current state (see FACES)."""
        face_state, expression = FACES.get(self.state, ('idle', None))
        self.face_state_pub.publish(String(data=face_state))
        if expression:
            self.face_expression_pub.publish(String(data=expression))
        self.face_for = self.state

    def listen(self) -> str:
        """Return the next sentence heard by the ESP32 mic, or '' if none (never waits)."""
        try:
            return self.heard.get_nowait()
        except queue.Empty:
            return ''

    def listen_loop(self):
        """
        Background thread: ESP32 mic -> VAD -> Whisper -> self.heard.

        Collects 30 ms frames while someone talks. Once they pause for
        SILENCE_LIMIT_SEC, the sentence is transcribed and queued for listen().
        """
        self.mic = Esp32Mic()  # waits here until the ESP32 is heard from
        self.speaker = Esp32Speaker(self.mic.esp_ip)
        vad = webrtcvad.Vad(VAD_MODE)
        speech = []  # frames of the sentence being spoken
        quiet = 0    # frames of silence since the last speech
        while True:
            frame = self.mic.read(FRAME_SIZE)
            if vad.is_speech(frame, SAMPLE_RATE):
                speech.append(frame)
                quiet = 0
            elif speech:
                speech.append(frame)  # keep short pauses between words
                quiet += 1
                if quiet * FRAME_DURATION_MS / 1000 >= SILENCE_LIMIT_SEC:
                    if (len(speech) - quiet) * FRAME_DURATION_MS / 1000 >= MIN_SPEECH_SEC:
                        self.transcribe(b''.join(speech))
                    speech, quiet = [], 0

    def transcribe(self, audio: bytes):
        """Turn one sentence of 16-bit audio into text and queue it for listen()."""
        samples = np.frombuffer(audio, np.int16).astype(np.float32) / 32768
        segments, _ = self.model.transcribe(samples, language='en')
        text = ' '.join(seg.text.strip() for seg in segments).strip()
        if text and text not in AVOID_WORDS:
            print(f'Heard: {text}')
            self.heard.put(text)

    def command(self, words: str) -> str:
        """Return the state a voice command asks for, or '' (see WAKE_WORDS and COMMANDS)."""
        words = words.lower()  # Ensure uniformity
        # TODO: In the future we look into a uniformity for spacing/punctuation too
        if any(wake in words for wake in WAKE_WORDS):
            for phrase, state in COMMANDS.items():
                if phrase in words:
                    return state
        return ''

    def speak(self, words: str = ''):
        """Connect the ESP32_Bridge to listen the audio for the speakers."""
        print(words)

    def get_button(self) -> bool:
        """Connect to the hardware to listen for ON/OFF switch data."""
        return True

    def get_heartrate_from_mmwave(self) -> float:
        """Latest heart rate from mmwave_node, or 0 if none in the last MAX_AGE s."""
        return self.fresh(MMWAVE_HR_TOPIC, 0)

    def get_presence_from_mmwave(self) -> bool:
        """Whether mmwave_node sees someone, False if no reading in the last MAX_AGE s."""
        return self.fresh(MMWAVE_PRESENCE_TOPIC, False)

    def get_heartrate_from_rppg(self) -> float:
        """Latest heart rate from rppg_node (camera), or 0 if none in the last MAX_AGE s."""
        return self.fresh(RPPG_HR_TOPIC, 0)

    def get_heartrate_from_ppg(self) -> float:
        """Latest heart rate from ppg_node, or 0 if none in the last MAX_AGE s."""
        return self.fresh(PPG_HR_TOPIC, 0)

    def get_mood_from_user(self) -> str:
        """Ask the user for their mood on the touchscreen pad."""
        return ''  # TODO: no touchscreen input yet

    def get_mood_from_camera(self) -> str:
        """Latest mood from emotion_node, or '' if none recently or the user is away."""
        mood = self.fresh(MOOD_TOPIC, '')
        return '' if mood == 'away' else mood

    def ekf(self) -> float:
        """
        Fuse the PPG, rPPG and mmWave heart rates into one BPM, or 0 if none is usable.

        Not an EKF yet: drops stale, out-of-range and outlier readings, then takes the
        average weighted by 1/sigma^2 (HR_SIGMA), so the more accurate sensors count more.
        """
        readings = {topic: self.fresh(topic, 0, log=False) for topic in HR_SIGMA}
        distance = self.fresh(MMWAVE_DISTANCE_TOPIC, 0, log=False)
        if not MMWAVE_RANGE_CM[0] <= distance <= MMWAVE_RANGE_CM[1]:
            readings[MMWAVE_HR_TOPIC] = 0  # too near or too far for a reliable heartbeat
        readings = {t: hr for t, hr in readings.items() if HR_RANGE[0] <= hr <= HR_RANGE[1]}

        if len(readings) >= 3:  # one sensor far from the other two is likely wrong
            middle = float(np.median(list(readings.values())))
            readings = {t: hr for t, hr in readings.items() if abs(hr - middle) <= OUTLIER_BPM}
        if not readings:
            return 0.0

        weights = {t: 1 / HR_SIGMA[t] ** 2 for t in readings}
        return sum(weights[t] * hr for t, hr in readings.items()) / sum(weights.values())

    def publish_fused(self):
        """Publish the fused heart rate on FUSED_HR_TOPIC, if any sensor gave a usable one."""
        bpm = self.ekf()
        if bpm:
            self.fused_pub.publish(Float32(data=float(bpm)))

    def loop(self):
        """
        Run one step of the main state machine (called every 0.1 s).

        States:
            Sleep: Until the button is turn on, the machine is asleep
            Idle: If the robot senses a human nearby, it will turn on
            Active: It begins sensing and logging data
            Ask_Mood: Ask the user for their mood
            Talking: Talk to the user
            Diagnosis: Diagnose the user
            Done: Finish the run
        """
        if self.state == 'Sleep':
            if self.get_button():
                self.state = 'Idle'

        if self.state == 'Idle':
            # begin
            if (self.get_presence_from_mmwave() or
                    self.get_heartrate_from_mmwave() != 0 or
                    self.get_heartrate_from_ppg() != 0 or
                    self.get_heartrate_from_rppg() != 0 or
                    self.get_mood_from_camera() != '' or
                    self.get_mood_from_user() != ''):
                self.state = 'Active'

        if self.state == 'Active':
            # On first startup, ask for the mood
            if self.is_startup:
                self.speak(words='Hello I am Baymax')
                self.is_startup = False
                self.state = 'Ask_Mood'

            # Gather data
            words = self.listen()

            # Be Ready to change states ("Baymax, check my vitals", ...)
            self.state = self.command(words) or self.state

            # TODO: Implement timeout to turn to idle then sleep later

        if self.state == 'Ask_Mood':
            self.speak(words='Hello, could I ask you what your mood currently is?')
            self.get_mood_from_camera()
            self.get_mood_from_user()
            self.state = 'Active'
        elif self.state == 'Talking':
            # Sentences are printed as they're heard; "Baymax, shutdown" ends the talk
            if self.command(self.listen()) == 'Active':
                self.state = 'Active'
        elif self.state == 'Diagnosis':
            self.speak(words="""This is a college student project.
                                Biometric data and insights are inaccurate.
                                Consult a doctor if you have health concern""")

            # TODO: implement these functions and use them to give user data
            self.get_heartrate_from_mmwave()
            self.heartrate = self.get_heartrate_from_ppg()
            self.get_heartrate_from_rppg()
            self.speak(words=f'Your heart rate is {self.heartrate}')
            self.state = 'Active'
        elif self.state == 'Done':
            self.finish()
            return

        if self.state != self.face_for:
            self.show_face()

    def finish(self):
        """
        Stop the robot, write the log to CSV, and end the program.

        The log is saved as run_YYYYMMDD_HHMMSS.csv in the current working
        directory.

        Raises:
            SystemExit: Stop rclpy.spin in main (this always occurs)
        """
        name = time.strftime('run_%Y%m%d_%H%M%S.csv')

        self.get_logger().info(f'saved {name}')
        raise SystemExit  # ends the program


def main():
    """Run the tag logger."""
    rclpy.init()
    try:
        rclpy.spin(HealthBot())
    except SystemExit:
        pass


if __name__ == '__main__':
    main()