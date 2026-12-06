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
from std_msgs.msg import Float32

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

# --- Paths/Ports ---

# --- Constants ---
TIMEOUT_UNTIL_SLEEP = 30*60  # 30 minutes
PPG_MAX_AGE = 3.0            # seconds before a PPG reading counts as stale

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

        # ESP32 mic and speaker (waits here until the ESP32 is heard from)
        self.mic = Esp32Mic()
        self.speaker = Esp32Speaker(self.mic.esp_ip)  # for speak(), once Kokoro is added
        self.heard = queue.Queue()                    # sentences heard, oldest first
        threading.Thread(target=self.listen_loop, daemon=True).start()

        # PPG heart rate from ppg_node
        self.ppg_hr = 0.0
        self.ppg_time = 0.0
        self.create_subscription(Float32, PPG_HR_TOPIC, self.ppg_cb, 10)

        # Setting up VADs
        self.stop = 0               # which stop we are at
        self.wait_start = time.time()
        self.frames = 0
        self.create_timer(0.1, self.loop)

    def ppg_cb(self, msg: Float32):
        """Store the latest heart rate published by ppg_node."""
        self.ppg_hr = float(msg.data)
        self.ppg_time = time.time()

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
        """Connect to ESP32 to get data from mmwave."""


    def get_heartrate_from_rppg(self) -> float:
        """Connect to arducam to get data from rppg."""

    def get_heartrate_from_ppg(self) -> float:
        """Latest heart rate from ppg_node, or 0 if none in the last PPG_MAX_AGE s."""
        if time.time() - self.ppg_time > PPG_MAX_AGE:
            return 0
        return self.ppg_hr

    def get_mood_from_user(self) -> str:
        """Ask the user for their mood on the touchscreen pad."""

    def get_mood_from_camera(self) -> str:
        """Connect to the arducam to guess the user's mood."""

    def ekf(self) -> float:
        """EKF fuse data from mmWave and rppg."""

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
            if (self.get_heartrate_from_mmwave() != 0 or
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