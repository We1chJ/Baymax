#!/usr/bin/env python3
"""Idle  — Listening (the state Baymax starts in)

No action. Listening.
Goes into active on the wake word ("Navi/Baymax"), or when someone arrives:
in front of the radar (mmWave presence) or a face on the camera, after nobody
was seen for AWAY_SEC
“Navi/Baymax, Shutdown” in any state comes back here

Active — Listening/Seeing/Waiting

Begin by saying “hello i am navi…”
Once awake, everything heard goes to the OpenAI LLM (no wake word needed), which
writes the reply and picks the next state from a fixed list (see llm_loop); this
code checks the pick and does the state's work. Without a key or internet, falls
back to the keyword COMMANDS

Ask_mood — on [Nav/Baymax, log my mood] or

First time booting up Active since last
A screen will flash on the display to ask the user
what their mood score is from 1-10.

Talking

on “Navi/Baymax, Id like to talk…”
end on “Navi/Baymax, Shutdown”

Go back to idle

Diagnosis — on “Navi/Baymax, check my vitals.”

Navi/Baymax says “This is a college student project
Biometric measurements and health insights may be inaccurate
Always consult a doctor if you have health concerns.”
Navi/Baymax will tell the user about their heart rate.
"""
import csv
import json
import math
import os
import time
import urllib.error
import urllib.request

# Image
import cv2
from cv_bridge import CvBridge

# ROS
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from sensor_msgs.msg import Image, LaserScan
from std_msgs.msg import Bool, Float32, Int16MultiArray, String

# Libraries for RT Audio
import queue
import threading
import numpy as np
import webrtcvad
from moonshine_voice import ModelArch, Transcriber, TranscriptEventListener, get_model_for_language

# Text to speech
import array
from scipy.signal import resample_poly
try:
    from piper_tts import PiperVoice
except ImportError:
    PiperVoice = None  # Piper not installed: speak() only prints

# --- Topics ---
IMAGE_TOPIC = '/camera/image_raw'
VOICE_TOPIC = '/microphone'       # esp32 node (std_msgs/Int16MultiArray, 16 kHz mono)
SPEAKER_TOPIC = '/speaker'        # to esp32 node (std_msgs/Int16MultiArray, 16 kHz mono)
PPG_HR_TOPIC = 'ppg/heart_rate'   # published by esp32 node (std_msgs/Float32, BPM)
PPG_FINGER_TOPIC = 'ppg/finger'   # esp32 node (std_msgs/Bool), 4 per second: finger on the sensor
RPPG_HR_TOPIC = '/rppg/heart_rate'            # rppg_node (std_msgs/Float32, BPM)
MMWAVE_HR_TOPIC = '/mmwave/heart_rate'        # mmwave_node (std_msgs/Float32, BPM)
MMWAVE_PRESENCE_TOPIC = '/mmwave/presence'    # mmwave_node (std_msgs/Bool)
MMWAVE_DISTANCE_TOPIC = '/mmwave/distance'    # mmwave_node (std_msgs/Float32, cm)
FUSED_HR_TOPIC = '/fsm/fused_heart_rate'      # from this node (std_msgs/Float32, BPM), see fuse_heart_rate()
MOOD_TOPIC = '/emotion/mood'                  # emotion_node (std_msgs/String)
FACE_EXPRESSION_TOPIC = '/face/expression'    # to face_node (std_msgs/String)
FSM_STATE_TOPIC = '/fsm/state'                # from this node (std_msgs/String), on every state change

# --- Paths/Ports ---

# --- Constants ---
MAX_AGE = 3.0                # seconds before a sensor reading counts as stale
AWAY_SEC = 5.0               # someone seen after nobody for this long = they arrived (wakes Idle)

# --- Heart-rate fusion (see fuse_heart_rate) ---
# How many BPM each sensor is typically off: rough guesses, replace with measured errors
HR_SIGMA = {PPG_HR_TOPIC: 3.0, MMWAVE_HR_TOPIC: 7.0, RPPG_HR_TOPIC: 8.0}
HR_RANGE = (40, 180)         # BPM outside this is a bad reading
OUTLIER_BPM = 15             # with 3 readings, drop any this far from the middle one
MMWAVE_RANGE_CM = (40, 150)  # mmWave heart rate is only trusted at this distance (cm)
# Method 2, 1-D Kalman filter (R = sigma^2 from HR_SIGMA)
KF_Q = 1.0                   # processing noise per second, BPM^2 per second the heart rate may drift: bigger = follows faster, noisier
KF_GATE = 3.0                # reject a reading more than this many sigma from the estimate
KF_RESET_SEC = 10.0          # no reading accepted for this long -> start over from the next one

# FSM state -> facial expression shown on the LCD, one of: neutral, attentive, surprised, excited,
# happy, laughing, angry, sad, scared, suspicious, confused, curious, proud, shy, unimpressed, sleepy
FACES = {
    'Idle': 'sleepy',          # half-closed, drowsy eyes: waiting for someone
    'Active': 'attentive',     # eyes open, looking at you: listening
    'Ask_Mood': 'curious',     # head tilted: asking how you feel
    'Talking': 'happy',        # smiling eyes: chatting
    'Diagnosis': 'suspicious', # one eye narrowed: examining you
}

# --- Voice Parameters ---
SAMPLE_RATE = 16000
FRAME_DURATION_MS = 30
FRAME_SIZE = int(SAMPLE_RATE * FRAME_DURATION_MS / 1000)
VAD_MODE = 3
SILENCE_LIMIT_SEC = 0.5     # pause that ends a sentence
MIN_SPEECH_SEC = 0.1
VOICE_PATH = os.path.join(os.path.dirname(os.path.realpath(__file__)),
                          'test_tts', 'en_US-lessac-medium.onnx')  # Piper voice for speak()
SPEAKER_VOLUME = 1.0        # gain on speak() audio: 0.5 = half the amplitude

# --- Voice commands: a waking word plus a phrase ---
WAKE_WORDS = ['baymax', 'bay max', 'navi', 'navy', 'babymax',  # Whisper often writes Navi as "Navy"
              # how Moonshine hears "Baymax" (tested on the Pi)
              'bmax', 'b max', 'vmax', 'v max', 'bamax', 'bmx', 'the max', 'the next', 'in x']

# Keyword commands: "Baymax, shut down" always (instant, offline); the rest only when
# there's no OpenAI key or OpenAI fails (otherwise the LLM picks the state)
COMMANDS = {
    'log my mood': 'Ask_Mood',
    'check my vitals': 'Diagnosis',
    'diagnose me': 'Diagnosis',
    'like to talk': 'Talking',
    'shutdown': 'Idle',
    'shut down': 'Idle',  # back to idle from any state, this also ends the talking stage
    'terminate': 'Idle'
}

# --- LLM (OpenAI Responses API): writes replies and picks the next state (see llm_loop) ---
ENV_PATH = os.path.expanduser('~/Baymax/.env')  # OPENAI_API_KEY=... (gitignored), if not in the environment
LLM_URL = 'https://api.openai.com/v1/responses'
LLM_MODEL = 'gpt-6-luna'     # OpenAI's efficient model for focused tasks (docs, Dec 2026)
LLM_TIMEOUT_SEC = 10.0       # give up (and use keyword commands) after this long
LLM_HISTORY = 20             # last messages of the conversation sent with each request
LLM_STATES = ['Active', 'Talking', 'Ask_Mood', 'Diagnosis', 'Idle']  # states the LLM may pick
LLM_SCHEMA = {               # the LLM must answer in exactly this shape
    'type': 'object',
    'properties': {
        'next_state': {'type': 'string', 'enum': LLM_STATES},
        'reply': {'type': 'string'},
    },
    'required': ['next_state', 'reply'],
    'additionalProperties': False,
}
LLM_TOOL_CALLS = 2           # most tool calls the LLM may make while answering one sentence
HR_WAIT_SEC = (3, 20)        # wait_for_heart_rate waits at least / at most this long
LLM_TOOLS = [{               # the LLM asks for these; the robot runs them (see run_llm_tool)
    'type': 'function',
    'name': 'wait_for_heart_rate',
    'description': 'Say something aloud, then wait for the sensors to measure a heart rate. Returns as '
                   'soon as there is a reading, or after `seconds`, with the heart rate (or "no reading") '
                   'and what each sensor sees now.',
    'parameters': {
        'type': 'object',
        'properties': {
            'say_first': {'type': 'string', 'description': 'Spoken before waiting, e.g. how to get into '
                                                           'position and to hold still.'},
            'seconds': {'type': 'integer', 'description': 'Longest wait, 3 to 20 seconds.'},
        },
        'required': ['say_first', 'seconds'],
        'additionalProperties': False,
    },
    'strict': True,
}]
LLM_INSTRUCTIONS = """You are Baymax, a friendly health companion robot made as a college student project.
Your reply is spoken aloud, so use one or two short, plain sentences: no lists, markdown or emoji.
What you hear comes from speech-to-text and may contain mistakes: answer what the person most likely meant.
Some of it may be background chatter not meant for you: then reply with an empty string and keep the current state.
Lines in [square brackets] are what the robot noticed, not speech.
Your reply is the only thing the robot says, so it must do the whole job of the state you pick.

If this is the first conversation since the robot started, briefly introduce yourself as Baymax and ask
how they are feeling (next_state Ask_Mood), and also answer anything they asked.

Pick next_state. Diagnosis, Ask_Mood and Talking are tasks: the robot stays in one until you pick
another state, so keep the current task's state while it is still going on, and pick Active (or the
state they now want) once it is done.
- Diagnosis: they want their vitals or heart rate checked. Say their heart rate from below. You may use
  up to three sentences here. If there is no reading yet, call wait_for_heart_rate: in say_first, tell
  them exactly what to fix based on the sensor status below (put a fingertip on the sensor, step closer
  or back to about 1 to 1.5 meters, face the camera, hold still), and wait about 15 seconds. Then tell
  them the heart rate it returns. If there is still no reading, say what is still missing from its sensor
  status and ask them to try again; stay in Diagnosis while they try. If there is a reading, you can
  briefly mention that facing the camera and keeping a fingertip on the sensor keeps it accurate.
  It is done once you have told them a reading and answered their questions about it, or they give up.
- Ask_Mood: they want to log their mood. Ask how they are feeling. It is done once they have told you
  how they feel and you have acknowledged it, or they don't want to say.
- Talking: they want to chat or have a longer conversation. It is done when they change the subject
  to something else or stop chatting.
- Idle: they say goodbye or ask you to stop, sleep or shut down. Say goodbye.
- Active: no task is going on.

Never diagnose or give medical advice beyond general wellbeing tips; suggest seeing a doctor for
health concerns. Only tell them the fused heart rate (below, or newer from wait_for_heart_rate), never
a single sensor's number, and never estimate or invent one. The sensor status is only for helping
them get a reading.

First conversation since the robot started: {first_time}
Current state: {state}
Latest heart rate (fused from the sensors): {heart_rate}
Sensor status: {sensors}
Mood seen by the camera: {mood}"""

# --- Avoid these words ---
AVOID_WORDS = ['Thank You.', 'Thanks for watching!', 'Thank you.', 'Cough',
               '.', 'You']
MOODS = []


def load_openai_key() -> str:
    """OPENAI_API_KEY from the environment, else from ENV_PATH; '' if neither has it."""
    key = os.environ.get('OPENAI_API_KEY', '')
    if not key and os.path.exists(ENV_PATH):
        with open(ENV_PATH) as f:
            for line in f:
                name, _, value = line.strip().partition('=')
                if name.strip() == 'OPENAI_API_KEY':
                    key = value.strip().strip('"\'')
    return key


def ask_openai(key: str, instructions: str, messages: list, run_tool=None) -> dict:
    """
    Ask the OpenAI Responses API; return its answer as {'next_state', 'reply'}.

    messages are {'role': 'user' or 'assistant', 'content': text}, oldest first. With
    run_tool(name, args) -> str, the LLM may call LLM_TOOLS first (up to LLM_TOOL_CALLS
    times): each call is run here and its result sent back for the final answer. Raises on
    network errors, timeouts, HTTP errors or a refusal, so the caller can fall back.
    """
    items = list(messages)
    for calls_made in range(LLM_TOOL_CALLS + 1):
        body = {
            'model': LLM_MODEL,
            'instructions': instructions,
            'input': items,
            'reasoning': {'effort': 'none'},   # no thinking time: fastest reply
            'service_tier': 'fast',            # Fast mode: up to 2.5x faster, 2x the price (docs)
            'max_output_tokens': 300,
            'store': False,                    # don't keep the conversation on OpenAI's side
            'text': {'format': {'type': 'json_schema', 'name': 'baymax_turn',
                                'strict': True, 'schema': LLM_SCHEMA}},
        }
        if run_tool:
            body['tools'] = LLM_TOOLS
            body['tool_choice'] = 'auto' if calls_made < LLM_TOOL_CALLS else 'none'  # last round: answer
            body['include'] = ['reasoning.encrypted_content']  # lets reasoning items be sent back (store off)
        data = post_openai(key, body)

        calls = [item for item in data.get('output', []) if item.get('type') == 'function_call']
        if calls and run_tool:
            # send back everything it said (the calls, any reasoning), then each call's result
            items += data['output']
            for call in calls:
                result = run_tool(call['name'], json.loads(call.get('arguments') or '{}'))
                items.append({'type': 'function_call_output', 'call_id': call['call_id'], 'output': result})
            continue

        for item in data.get('output', []):
            for part in item.get('content') or []:
                if part.get('type') == 'output_text':
                    return json.loads(part['text'])
                if part.get('type') == 'refusal':
                    raise RuntimeError(f'refused: {part.get("refusal")}')
        raise RuntimeError(f'no answer (status {data.get("status")})')
    raise RuntimeError('no answer after tool calls')


def post_openai(key: str, body: dict) -> dict:
    """POST one request body to the Responses API and return the parsed JSON response."""
    request = urllib.request.Request(
        LLM_URL, data=json.dumps(body).encode(),
        headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=LLM_TIMEOUT_SEC) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:  # bad key, no credit, bad request: OpenAI says why
        raise RuntimeError(f'HTTP {e.code}: {e.read()[:300].decode(errors="replace")}') from e


class LineCollector(TranscriptEventListener):
    """Moonshine listener that keeps the text of every finished line."""

    def __init__(self):
        super().__init__()
        self.lines = []

    def on_line_completed(self, event):
        self.lines.append(event.line.text.strip())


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

        # Current state, published on every change (see the state setter); transient local:
        # a subscriber that starts later still gets the latest one
        self.state_pub = self.create_publisher(
            String, FSM_STATE_TOPIC, QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.state = 'Idle'

        self.heartrate = -1         # Represents no heartrate yet logged

        # Setting up Voice models
        # Moonshine Tiny Streaming: ~0.04 s after you stop talking on an idle Pi, but less accurate
        # than SMALL_STREAMING (~0.7 s). Whisper base.en was ~2.7 s.
        # Loads from ~/.cache/moonshine_voice; downloads only if the model is missing there.
        path, arch = get_model_for_language('en', ModelArch.TINY_STREAMING)
        self.transcriber = Transcriber(model_path=path, model_arch=arch)

        # ESP32 mic and speaker, through the esp32 node
        self.mic_audio = queue.Queue()                # mic samples (bytes) not yet read by listen_loop
        self.create_subscription(Int16MultiArray, VOICE_TOPIC,
                                 lambda msg: self.mic_audio.put(msg.data.tobytes()), 50)
        self.speaker_pub = self.create_publisher(Int16MultiArray, SPEAKER_TOPIC, 10)  # for speak()
        self.heard = queue.Queue()                    # sentences heard, oldest first

        # Text to speech: speak_loop turns queued sentences into audio, so loop() never waits
        self.voice = None
        self.to_say = queue.Queue()                   # sentences waiting to be spoken
        if PiperVoice is None:
            self.get_logger().warn('piper_tts not installed: speak() will only print')
        elif not os.path.exists(VOICE_PATH):
            self.get_logger().warn(f'no Piper voice at {VOICE_PATH}: speak() will only print')
        else:
            self.voice = PiperVoice.load(VOICE_PATH)
            threading.Thread(target=self.speak_loop, daemon=True).start()
        threading.Thread(target=self.listen_loop, daemon=True).start()

        # OpenAI LLM: llm_loop answers what was heard, so loop() never waits on the network
        self.llm_key = load_openai_key()
        self.llm_in = queue.Queue()   # ('heard' | 'said' | 'reset', text, context) for llm_loop, in order
        self.llm_out = queue.Queue()  # (sentence, next state or None if OpenAI failed, reply) for loop()
        if self.llm_key:
            threading.Thread(target=self.llm_loop, daemon=True).start()
        else:
            self.get_logger().warn(f'no OPENAI_API_KEY (environment or {ENV_PATH}): '
                                   'using keyword commands only')

        # Sensor topics: each callback stores the latest value and when it arrived
        self.latest = {}  # topic -> (value, time.time() it arrived)
        for topic, msg_type in [(PPG_HR_TOPIC, Float32), (RPPG_HR_TOPIC, Float32),
                                (MMWAVE_HR_TOPIC, Float32), (MMWAVE_PRESENCE_TOPIC, Bool),
                                (MMWAVE_DISTANCE_TOPIC, Float32), (MOOD_TOPIC, String),
                                (PPG_FINGER_TOPIC, Bool)]:
            self.create_subscription(
                msg_type, topic,
                lambda msg, t=topic: self.latest.update({t: (msg.data, time.time())}), 10)

        # Face on the LCD (through face_node)
        self.face_expression_pub = self.create_publisher(String, FACE_EXPRESSION_TOPIC, 10)
        self.face_for = None        # FSM state the face was last set for
        self.prev_state = None      # state at the end of the last loop() step: tells a state was just entered
        self.last_seen = 0.0        # time.time() someone was last in front of the radar or camera

        # Fused heart rate, once a second (see fuse_heart_rate)
        self.kf_x = None            # Kalman estimate of the heart rate (BPM), None = not started
        self.kf_P = 0.0             # its variance (BPM^2): how unsure the estimate is
        self.kf_t = 0.0             # time of the last predict
        self.kf_last_accept = 0.0   # time a reading was last accepted
        self.kf_used = {}           # topic -> arrival time of the last reading already used
        self.fused_bpm = 0.0        # latest fused heart rate, 0 = none (for Diagnosis and the LLM)
        self.fused_pub = self.create_publisher(Float32, FUSED_HR_TOPIC, 10)
        self.create_timer(1.0, self.publish_fused)

        # Setting up VADs
        self.stop = 0               # which stop we are at
        self.wait_start = time.time()
        self.frames = 0
        self.create_timer(0.1, self.loop)

    @property
    def state(self) -> str:
        """Current FSM state (Idle, Active, Ask_Mood, Talking, Diagnosis)."""
        return self._state

    @state.setter
    def state(self, new: str):
        """Change state; publish it on FSM_STATE_TOPIC if it changed, even if it lasts one tick."""
        if new != getattr(self, '_state', None):
            self.state_pub.publish(String(data=new))
        self._state = new

    def fresh(self, topic: str, default, log: bool = True):
        """Return the latest value on a topic, or default if none arrived in the last MAX_AGE s."""
        value, when = self.latest.get(topic, (default, 0.0))
        value = value if time.time() - when <= MAX_AGE else default
        if log:
            self.get_logger().info(f'{topic}: {value}')
        return value

    def show_face(self):
        """Set the face on the LCD to the one for the current state (see FACES)."""
        # face_node puts the face in its plain 'idle' pose so the expression shows
        self.face_expression_pub.publish(String(data=FACES.get(self.state, 'neutral')))
        self.face_for = self.state

    def listen(self) -> str:
        """Return the next sentence heard by the ESP32 mic, or '' if none (never waits)."""
        try:
            return self.heard.get_nowait()
        except queue.Empty:
            return ''

    def listen_loop(self):
        """
        Background thread: ESP32 mic (VOICE_TOPIC) -> VAD -> Moonshine -> self.heard.

        Streams 30 ms frames into Moonshine while someone talks, so it transcribes as
        they speak. Once they pause for SILENCE_LIMIT_SEC, the sentence's text is
        queued for listen().
        """
        vad = webrtcvad.Vad(VAD_MODE)
        stream = None  # Moonshine stream of the sentence being spoken
        frames = 0     # frames fed to it
        quiet = 0      # frames of silence since the last speech
        buf = b''      # mic samples received but not yet cut into frames
        while True:
            while len(buf) < 2 * FRAME_SIZE:
                buf += self.mic_audio.get()  # waits for the esp32 node to publish more
            frame, buf = buf[:2 * FRAME_SIZE], buf[2 * FRAME_SIZE:]
            is_speech = vad.is_speech(frame, SAMPLE_RATE)
            if is_speech and stream is None:  # a sentence starts
                lines = LineCollector()
                stream = self.transcriber.create_stream()
                stream.add_listener(lines)
                stream.start()
                frames = 0
            if stream is None:
                continue
            # pauses between words are fed too
            stream.add_audio((np.frombuffer(frame, np.int16) / 32768).tolist(), SAMPLE_RATE)
            frames += 1
            quiet = 0 if is_speech else quiet + 1
            if quiet * FRAME_DURATION_MS / 1000 >= SILENCE_LIMIT_SEC:  # the sentence ends
                start = time.monotonic()
                stream.stop()  # finishes the last line
                stream.close()
                stream = None
                text = ' '.join(lines.lines).strip()
                if ((frames - quiet) * FRAME_DURATION_MS / 1000 >= MIN_SPEECH_SEC
                        and text and text not in AVOID_WORDS):
                    print(f'Heard ({time.monotonic() - start:.1f} s): {text}')
                    self.heard.put(text)

    def has_wake_word(self, words: str) -> bool:
        """Whether a sentence contains a wake word (see WAKE_WORDS)."""
        words = words.lower()
        return any(wake in words for wake in WAKE_WORDS)


    def command(self, words: str) -> str:
        """Return the state a voice command asks for, or '' (see WAKE_WORDS and COMMANDS)."""
        words = words.lower()  # Ensure uniformity
        # TODO: In the future we look into a uniformity for spacing/punctuation too
        if self.has_wake_word(words):
            for phrase, state in COMMANDS.items():
                if phrase in words:
                    return state
        return ''

    def speak(self, words: str = '', record: bool = True):
        """Say words on the ESP32 speaker (see speak_loop); returns right away.

        record: add them to the LLM's conversation (False for the LLM's own replies,
        which llm_loop has already added).
        """
        words = ' '.join(words.split())  # drop the newlines/indents of multi-line strings
        print(f'Saying: {words}')
        if self.voice and words:
            self.to_say.put(words)
        if record and words:
            self.tell_llm('said', words)

    def tell_llm(self, kind: str, text: str = '', context: dict = None):
        """Queue something for llm_loop: 'heard' (answer it), 'said' (by the robot) or 'reset'."""
        if self.llm_key:
            self.llm_in.put((kind, text, context))

    def llm_context(self) -> dict:
        """What the LLM is told about now: the state, the fused heart rate and the camera's mood."""
        mood = self.fresh(MOOD_TOPIC, '', log=False)
        return {'first_time': 'yes' if self.is_startup else 'no',
                'state': self.state,
                'heart_rate': f'{self.fused_bpm:.0f} BPM' if self.fused_bpm else 'no reading',
                'sensors': self.sensor_status(),
                'mood': mood if mood not in ('', 'away') else 'unknown'}

    def sensor_status(self) -> str:
        """What each heart-rate sensor sees now, in words, so the LLM can say what to fix."""
        def reading(topic):
            bpm = self.fresh(topic, 0, log=False)
            return 'has a reading' if bpm else 'no reading'

        finger = self.fresh(PPG_FINGER_TOPIC, None, log=False)
        ppg = ('no data' if finger is None else 'finger on it' if finger else 'no finger on it')

        mood = self.fresh(MOOD_TOPIC, '', log=False)
        face = 'face seen' if mood not in ('', 'away') else 'no face seen'

        low, high = MMWAVE_RANGE_CM
        distance = self.fresh(MMWAVE_DISTANCE_TOPIC, 0, log=False)
        if not distance:
            where = 'nobody detected'
        elif distance < low:
            where = f'person at {distance:.0f} cm, too close (needs {low} to {high} cm)'
        elif distance > high:
            where = f'person at {distance:.0f} cm, too far (needs {low} to {high} cm)'
        else:
            where = f'person at {distance:.0f} cm, good distance'

        return (f'fingertip sensor: {reading(PPG_HR_TOPIC)}, {ppg}; '
                f'camera: {reading(RPPG_HR_TOPIC)}, {face} (needs about 6 s of a steady face); '
                f'radar: {reading(MMWAVE_HR_TOPIC)}, {where}')

    def run_llm_tool(self, name: str, args: dict) -> str:
        """Run a tool the LLM called (see LLM_TOOLS), on the llm_loop thread; return its result as JSON."""
        if name != 'wait_for_heart_rate':
            return json.dumps({'error': f'unknown tool {name}'})
        self.speak(args.get('say_first', ''), record=False)
        seconds = min(max(args.get('seconds', 15), HR_WAIT_SEC[0]), HR_WAIT_SEC[1])
        start = time.time()
        # the sensors keep measuring while it talks; stop early on a reading or "shut down"
        while time.time() - start < seconds and not self.fused_bpm and self.state != 'Idle':
            time.sleep(0.5)
        return json.dumps({
            'waited_seconds': round(time.time() - start),
            'heart_rate': f'{self.fused_bpm:.0f} BPM' if self.fused_bpm else 'no reading',
            'sensor_status': self.sensor_status(),
        })

    def hear(self, words: str):
        """Act on a sentence heard while awake: the LLM answers it, unless it's "Baymax, shut down"."""
        if self.command(words) == 'Idle':
            self.state = 'Idle'                                # instant, and works offline
        elif self.llm_key:
            self.tell_llm('heard', words, self.llm_context())  # answer comes back in llm_out
        else:
            self.state = self.command(words) or self.state     # no key: keyword commands

    def llm_loop(self):
        """
        Background thread: answer each heard sentence with OpenAI, one at a time, in order.

        Keeps the conversation (what was heard and said) so the LLM has context; 'reset'
        starts a new one. Puts (sentence, next_state, reply) in llm_out for loop(), with
        next_state None if OpenAI failed (no internet, bad key, timeout...).
        """
        history = []
        while True:
            kind, text, context = self.llm_in.get()
            if kind == 'reset':
                history.clear()
                continue
            if kind == 'said':
                history.append({'role': 'assistant', 'content': text})
                continue
            history.append({'role': 'user', 'content': text})
            start = time.monotonic()
            try:
                answer = ask_openai(self.llm_key, LLM_INSTRUCTIONS.format(**context),
                                    history[-LLM_HISTORY:], run_tool=self.run_llm_tool)
                next_state, reply = answer['next_state'], answer['reply'].strip()
            except Exception as e:  # network, timeout, HTTP, refusal, bad JSON: fall back
                self.get_logger().warn(f'OpenAI failed, using keyword commands: {e}')
                self.llm_out.put((text, None, ''))
                continue
            # print(f'LLM ({time.monotonic() - start:.1f} s): {next_state} | {reply}')
            if reply:
                history.append({'role': 'assistant', 'content': reply})
            self.llm_out.put((text, next_state, reply))

    def speak_loop(self):
        """Background thread: Piper text -> 16 kHz audio -> SPEAKER_TOPIC, one sentence at a time.

        Piper makes the audio one sentence at a time; each is sent as soon as it is ready, so the
        first sentence plays while the rest are still being made (the esp32 node queues them in order).
        """
        while True:
            words = self.to_say.get()
            for chunk in self.voice.synthesize(words):
                audio = chunk.audio_int16_array.astype(np.float32)
                audio = resample_poly(audio, SAMPLE_RATE, chunk.sample_rate)  # Piper is 22.05 kHz
                audio = np.clip(audio * SPEAKER_VOLUME, -32768, 32767).astype(np.int16)
                self.speaker_pub.publish(Int16MultiArray(data=array.array('h', audio.tobytes())))

    def get_heartrate_from_mmwave(self) -> float:
        """Latest heart rate from mmwave_node, or 0 if none in the last MAX_AGE s."""
        return self.fresh(MMWAVE_HR_TOPIC, 0)

    def someone_here(self) -> bool:
        """Whether the mmWave senses someone or the camera sees a face (not logged: runs every tick)."""
        mood = self.fresh(MOOD_TOPIC, '', log=False)
        return bool(self.fresh(MMWAVE_PRESENCE_TOPIC, False, log=False)) or mood not in ('', 'away')

    def get_heartrate_from_rppg(self) -> float:
        """Latest heart rate from rppg_node (camera), or 0 if none in the last MAX_AGE s."""
        return self.fresh(RPPG_HR_TOPIC, 0)

    def get_heartrate_from_ppg(self) -> float:
        """Latest heart rate from the esp32 node's PPG sensor, or 0 if none in the last MAX_AGE s."""
        return self.fresh(PPG_HR_TOPIC, 0)

    def get_mood_from_user(self) -> str:
        """Ask the user for their mood on the touchscreen pad."""
        return ''  # TODO: no touchscreen input yet

    def get_mood_from_camera(self) -> str:
        """Latest mood from emotion_node, or '' if none recently or the user is away."""
        mood = self.fresh(MOOD_TOPIC, '')
        return '' if mood == 'away' else mood

    def fuse_heart_rate(self) -> float:
        """
        Fuse the PPG, rPPG and mmWave heart rates into one BPM, or 0 if none is usable yet.

        Method 2, 1-D Kalman filter: keeps one estimate of the heart rate (kf_x) and how
        unsure it is (kf_P). Time passing makes it less sure (kf_predict); each new reading
        pulls the estimate toward it, more for accurate sensors (small HR_SIGMA) and less
        when the estimate is already sure (kf_update). Readings far off are rejected.
        """
        # --- Method 1: weighted average of the latest readings (kept for comparison) ---
        # Drops stale, out-of-range and outlier readings, then averages the rest weighted
        # by 1/sigma^2 (HR_SIGMA). No memory between calls.
        #
        # readings = {topic: self.fresh(topic, 0, log=False) for topic in HR_SIGMA}
        # distance = self.fresh(MMWAVE_DISTANCE_TOPIC, 0, log=False)
        # if not MMWAVE_RANGE_CM[0] <= distance <= MMWAVE_RANGE_CM[1]:
        #     readings[MMWAVE_HR_TOPIC] = 0  # too near or too far for a reliable heartbeat
        # readings = {t: hr for t, hr in readings.items() if HR_RANGE[0] <= hr <= HR_RANGE[1]}
        #
        # if len(readings) >= 3:  # one sensor far from the other two is likely wrong
        #     middle = float(np.median(list(readings.values())))
        #     readings = {t: hr for t, hr in readings.items() if abs(hr - middle) <= OUTLIER_BPM}
        # if not readings:
        #     return 0.0
        #
        # weights = {t: 1 / HR_SIGMA[t] ** 2 for t in readings}
        # return sum(weights[t] * hr for t, hr in readings.items()) / sum(weights.values())

        # --- Method 2: 1-D Kalman filter ---
        now = time.time()
        if self.kf_x is not None:
            self.kf_predict(now)

        distance = self.fresh(MMWAVE_DISTANCE_TOPIC, 0, log=False)
        for topic, sigma in HR_SIGMA.items():
            value, when = self.latest.get(topic, (0, 0.0))
            if when <= self.kf_used.get(topic, 0.0) or now - when > MAX_AGE:
                continue  # nothing new from this sensor: each reading is used only once
            self.kf_used[topic] = when
            if not HR_RANGE[0] <= value <= HR_RANGE[1]:
                continue
            if topic == MMWAVE_HR_TOPIC and not MMWAVE_RANGE_CM[0] <= distance <= MMWAVE_RANGE_CM[1]:
                continue  # too near or too far for a reliable heartbeat
            if self.kf_update(value, sigma ** 2, now):
                self.kf_last_accept = now

        if self.kf_x is not None and now - self.kf_last_accept > KF_RESET_SEC:
            self.kf_x = None  # stuck rejecting everything (or no data): restart from the next reading
        return self.kf_x or 0.0

    def kf_predict(self, now: float):
        """Kalman predict: the heart rate may have drifted since the last step, so be less sure."""
        self.kf_P += KF_Q * (now - self.kf_t)
        self.kf_t = now

    def kf_update(self, z: float, R: float, now: float) -> bool:
        """Kalman update with reading z of variance R; return False if it was rejected as an outlier."""
        if self.kf_x is None:  # first reading: start from it, as unsure as the sensor
            self.kf_x, self.kf_P, self.kf_t = z, R, now
            return True
        y = z - self.kf_x            # innovation: how far the reading is from the estimate
        S = self.kf_P + R            # expected spread of y
        if y * y > KF_GATE ** 2 * S:
            return False             # more than KF_GATE sigma off: likely a bad reading
        K = self.kf_P / S            # Kalman gain (0..1): how much to trust this reading
        self.kf_x += K * y
        self.kf_P *= 1 - K
        return True

    def publish_fused(self):
        """Publish the fused heart rate on FUSED_HR_TOPIC, if any sensor gave a usable one."""
        bpm = self.fuse_heart_rate()
        self.fused_bpm = bpm
        if bpm:
            self.fused_pub.publish(Float32(data=float(bpm)))

    def loop(self):
        """
        Run one step of the main state machine (called every 0.1 s).

        States:
            Idle: Wakes up on the wake word, or when someone arrives (mmWave presence or a face)
            Active: Everything heard goes to the LLM, which replies and picks the next state
            Ask_Mood: Ask the user for their mood (until the LLM decides it's done)
            Talking: Conversation with the LLM (same as Active, happier face)
            Diagnosis: The fused heart rate (until the LLM decides it's done)
            Without the LLM, Ask_Mood and Diagnosis say fixed lines and go straight back to Active
        """
        # Someone "arrives" when seen after nobody for AWAY_SEC. Tracked in every state, so after
        # "Baymax, shut down" Idle doesn't wake again until they leave and come back
        arrived = False
        if self.someone_here():
            arrived = time.time() - self.last_seen > AWAY_SEC
            self.last_seen = time.time()

        if self.state == 'Idle':
            # The wake word or someone arriving wakes it, into a new conversation; what woke it
            # goes to the LLM, which greets them ("Baymax, check my vitals" goes straight to Diagnosis)
            words = self.listen()
            if self.has_wake_word(words) or arrived:
                self.state = 'Active'
                self.tell_llm('reset')
                if words:
                    self.hear(words)
                elif self.llm_key:
                    self.hear('[Someone just walked up to you and has not said anything yet.]')

        # The LLM's answers (see llm_loop): say the reply, then go to the state it picked.
        # Code has the last word: only LLM_STATES, and only while still in a chat state
        llm_spoke = False  # the LLM's reply already did this state's talking: skip the fixed lines
        while not self.llm_out.empty():
            words, next_state, reply = self.llm_out.get()
            if self.state == 'Idle':
                continue                                   # e.g. shut down while it was thinking
            if next_state is None:                         # OpenAI failed: keyword commands
                next_state = self.command(words) or self.state
            if reply:
                self.speak(reply, record=False)
                llm_spoke = True
            if next_state in LLM_STATES:
                self.state = next_state

        if self.state == 'Active' and self.is_startup:
            # On first startup, greet and ask for the mood (with the LLM, its reply does this)
            self.is_startup = False
            if not self.llm_key:
                self.speak(words='Hello I am Baymax')
                self.state = 'Ask_Mood'

        if self.state != 'Idle':
            # Awake (any state): every sentence goes to the LLM, no wake word needed
            words = self.listen()
            if words:
                self.hear(words)

            # TODO: Implement timeout to turn back to idle

        # Ask_Mood and Diagnosis are tasks: with the LLM they last until it picks another state.
        # Without it (no key, OpenAI failed, empty reply) nothing would end them, so on entering
        # one say the fixed lines and go straight back to Active
        just_entered = self.state != self.prev_state
        if self.state == 'Ask_Mood' and just_entered:
            self.get_mood_from_camera()
            self.get_mood_from_user()
            if not llm_spoke:
                self.speak(words='Hello, could I ask you what your mood currently is?')
                self.state = 'Active'
        elif self.state == 'Diagnosis' and just_entered:
            if self.fused_bpm:
                self.heartrate = round(self.fused_bpm)
            if not llm_spoke:
                self.speak(words="""This is a college student project.
                                    Biometric data and insights are inaccurate.
                                    Consult a doctor if you have health concern""")
                if self.fused_bpm:
                    self.speak(words=f'Your heart rate is about {self.heartrate} beats per minute')
                else:
                    self.speak(words="I can't read your heart rate right now")
                self.state = 'Active'

        self.prev_state = self.state
        if self.state != self.face_for:
            self.show_face()


def main():
    """Run the tag logger."""
    rclpy.init()
    try:
        rclpy.spin(HealthBot())
    except SystemExit:
        pass


if __name__ == '__main__':
    main()