# Baymax

**Things to talk about in the report**

- Comparison of the speech-to-text models: Vosk, Whisper (large-v3, base / base.en), Moonshine Tiny Streaming vs Small Streaming. Compare speed vs accuracy on the Pi.
  - Data for plots: `HealthBot/results/stt_benchmark_summary.csv` (one row per model) and `stt_benchmark_sentences.csv` (every sentence: transcript, latency, word errors, command detected). All tests 2026-12-08 on the Pi 5 CPU.
  - Setup: ESP32 mic → 16 kHz over USB → FSM. webrtcvad (mode 3, 30 ms frames) ends a sentence after 0.5 s of silence. Latency = time from the end of that silence to the text.
  - Test clip `stt_test.wav`: one speaker, 4 commands ("Baymax, check my vitals / log my mood / I'd like to talk / shutdown", 15 words) plus 2 noise segments. Word accuracy = 1 − word edit distance / 15. Commands = how many of the 4 `FSM.command()` maps to the right state.
  - Round 1, Whisper sizes (faster-whisper, int8, beam 5, Pi idle): `base.en` + `initial_prompt="Baymax."` was best at 86.7%. small.en 53.3%, tiny.en 40.0%, base and base.en without the prompt 33.3%, distil-small.en 20.0%. A bigger model wasn't better here (small.en < base.en) and was ~3.6× slower (62.9 s vs 17.3 s for the 6 segments).
  - The "Baymax." prompt is what fixes the name. Without it Whisper wrote "VMAX", "pre-max", "He maxed".
  - Rejected: the whole command list as the prompt. It scored 100% only because the answers were in the prompt, it heard commands in plain noise, and one run hung for ~63 s.
  - Why Whisper is slow: it always encodes a 30 s window, even for a 1 s command, so base.en costs ~2.5 s per sentence no matter how short (0.5 s noise segments still took 2.5 s). Faster decoding (beam 1, no timestamps) only trims the rest:
    - base.en: 2.73 s avg (max 3.03 s), 80% accuracy.
    - tiny.en: 2.59 s avg but 6.7% accuracy; it repeated itself on one sentence (8.36 s, "Check my v-max" ×3).
  - Round 2, Moonshine (`moonshine-voice` 0.1.6, Pi idle, audio fed in real time like the mic):

    | Model | Avg latency | Max | Word accuracy | Commands |
    |---|---|---|---|---|
    | Tiny Streaming | 0.04 s | 0.11 s | 33.3% | 2/4 |
    | Small Streaming | 0.67 s | 1.41 s | 53.3% | 4/4 |
    | Medium Streaming | 0.85 s | 2.06 s | 46.7% | 2/4 |
    | Tiny (non-streaming) | 0.14 s | 0.48 s | 33.3% | 1/4 |
    | Base (non-streaming) | 0.53 s | 1.19 s | 26.7% | 1/4 |

    There is no Base Streaming model for English.
  - Why Moonshine is faster: its encoder only processes the audio it gets, and the streaming models transcribe while you talk, so little is left to do after the silence.
  - Moonshine has no prompt, so it rarely spells "Baymax" right ("Bmax", "Vmax", "In X", "The next", "The Max", "BMX", "Bamax"). Fix: those spellings were added to `WAKE_WORDS` in FSM.py.
    - Caveat: the list was built from this same clip, so the command scores are optimistic.
    - Risk: everyday words like "the next" plus a command phrase could trigger a command.
  - Live on the robot (full launch, all nodes sharing the CPU, free conversation):
    - Small Streaming: 1.32 s avg (0.0–1.9 s, 10 sentences). The other nodes roughly double its idle time.
    - Tiny Streaming: 0.39 s avg (0.0–1.7 s, 12 sentences).
    - By eye, both got conversational sentences right ("My name's Jack.", "I'm not really happy, to be honest.").
    - Tiny heard the name as "Baymax.", "I'll be max." and "Happy Mics.".
    - Long sentences get split at 0.5 s pauses.
  - Current choice: Moonshine Tiny Streaming (FSM.py). Path: Whisper base (start) → base.en + prompt (most accurate, ~2.7 s, felt slow) → Moonshine Small Streaming → Tiny Streaming (fastest).
  - What's left of the delay: the fixed 0.5 s silence wait, which decides when a sentence has ended. Shorter is faster but cuts off mid-sentence pauses. Ideas, not tried:
    - 0.3 s silence;
    - act on Moonshine's in-progress text for commands;
    - pause rPPG/emotion while someone talks.
  - Not tested:
    - Vosk: fast and streaming, and can be limited to a command list, but weaker on free speech.
    - Whisper large-v3: too big for the Pi 5 CPU per Moonshine's table.
    - whisper.cpp.
    - Parakeet TDT 0.11B via sherpa-onnx: 4.2% WER and RTF 0.12 on a Pi CM5, but 1.2 GB RAM (third-party blog).
  - Moonshine's own Pi 5 numbers (vendor, not independent): Tiny Streaming 237 ms, Small Streaming 527 ms, Medium Streaming 802 ms, vs Whisper Tiny 5863 ms and Whisper Small 10397 ms.
  - Limits: one speaker, one 15-word clip, one run per model. Round 1 timed only the total per model, and its first sentence included model warm-up, so it has no per-sentence latency.
  - Side notes:
    - Speech was clipping at the mic (peak −0.2 dBFS) before; now −5 to −15 dBFS.
    - The Pi's internet was ~18 KB/s, so `pip` and model downloads failed. The Moonshine wheel and models (614 MB) were downloaded on the Mac and copied over.
- Comparison of the heart-rate sensor fusion algorithms: Method 1 (confidence-weighted fusion) vs Method 2 (1-D Kalman filter).

plug in the power for tpsekaer into the wall constant power supply. Battery bank will go idle and not supply enough current after a while

HealthBot: a Raspberry Pi 5 robot that reads heart rate (fingertip PPG, camera
rPPG, 60 GHz mmWave), mood and voice, and shows an animated face on a 3.5" LCD. The face engine is a
Python port of [bloub](https://github.com/jeremy-prt/bloub) (MIT, see `LICENSE-bloub`).

## Handy commands

Run these on the Pi (`ssh baymax@192.168.17.1`). Every new terminal needs the two
`source` lines first.

```bash
# Every terminal
source /opt/ros/jazzy/setup.bash
source ~/Baymax/install/setup.bash

# Build (after pulling or editing code)
cd ~/Baymax && colcon build --packages-select HealthBot --symlink-install

# Run everything (all nodes + the face on the LCD; Ctrl+C stops it all)
ros2 launch HealthBot healthbot.launch.py

# Run one node
ros2 run HealthBot <camera|rppg|emotion|mmwave|esp32|face|FSM>

# Record every topic except the camera images (Ctrl+C to stop)
ros2 bag record -a -x "/camera/.*" -o hr_test
ros2 bag info hr_test         # what was recorded
ros2 bag play hr_test         # replay it as if live

# Check topics
ros2 topic list
ros2 topic echo /ppg/heart_rate
ros2 topic echo /rppg/heart_rate
ros2 topic echo /mmwave/heart_rate
ros2 topic hz /camera/image_raw

# Live camera stream in a browser
ros2 run web_video_server web_video_server
```

With `web_video_server` running, open these on the computer:

```
http://192.168.17.1:8080/stream?topic=/camera/image_raw&qos_profile=sensor_data
http://192.168.17.1:8080/stream?topic=/camera/face&qos_profile=sensor_data
```

If `ros2 bag record` rejects `-x`, your ROS version may call it `--exclude-regex`;
check `ros2 bag record -h`.

## Setup

1. Power up the Pi and connect it to Olin Robotics
2. On the computer, connect to Olin Robotics
3. Run `ssh baymax@192.168.17.1` (don't use `.local`, multicast doesn't work there)

### Face and IP address on the LCD (one time)

At boot the LCD shows the login screen with the Pi's IP address. The face only
runs while `ros2 launch HealthBot healthbot.launch.py` is running; Ctrl+C stops it
and the terminal comes back.

```bash
# 1. install the face service, but don't start it at boot
sudo systemctl disable --now baymax
sudo cp ~/Baymax/scripts/baymax.service /etc/systemd/system/baymax.service
sudo systemctl daemon-reload

# 2. let the launch file start/stop the face without a password (checked before installing)
echo 'baymax ALL=(root) NOPASSWD: /usr/bin/systemctl start baymax, /usr/bin/systemctl stop baymax' > /tmp/baymax-face
sudo visudo -cf /tmp/baymax-face && sudo install -m 440 /tmp/baymax-face /etc/sudoers.d/baymax-face

# 3. show the Wi-Fi IP address on the login screen
printf '%s\n' 'IP: \4{wlan0}' | sudo tee -a /etc/issue
```

The IP line is blank if Wi-Fi isn't connected yet; press Enter on a keyboard to
redraw it.

### OpenAI key (one time)

FSM sends what it hears to OpenAI, which writes Baymax's replies and picks the next
state. Without a key (or without internet) it falls back to the keyword commands.

1. Create a key at https://platform.openai.com/api-keys (the account needs billing set up).
2. Put it in `~/Baymax/.env` on the Pi. `.env` is in `.gitignore`, so it is never committed.

```bash
nano ~/Baymax/.env          # add one line:  OPENAI_API_KEY=sk-...   then Ctrl+O, Enter, Ctrl+X
chmod 600 ~/Baymax/.env     # only the baymax user can read it
```

An `OPENAI_API_KEY` environment variable, if set, is used instead of the file.

### Web video server (one time)

```bash
sudo apt install -y ros-jazzy-web-video-server
```

### Camera on the Pi (one time)

The Pi runs Ubuntu 24.04, which has no `python3-picamera2` package, so the camera
libraries are built from source.

```bash
# 1. let the baymax user open the camera, then log out and back in (or reboot)
sudo usermod -aG video baymax

# 2. build tools and packages
sudo apt install -y git meson ninja-build pkg-config cmake python3-jinja2 python3-yaml python3-ply \
  libyaml-dev libgnutls28-dev openssl libdw-dev libudev-dev libevent-dev libdrm-dev libfmt-dev \
  libjpeg-dev libtiff-dev libpng-dev python3-pybind11 pybind11-dev python3-dev libboost-dev \
  nlohmann-json3-dev python3-numpy python3-opencv opencv-data ros-jazzy-cv-bridge python3-pip libcap-dev

# 3. libpisp (Pi 5 image processing)
cd ~ && git clone https://github.com/raspberrypi/libpisp.git && cd libpisp
meson setup build && meson compile -C build && sudo meson install -C build

# 4. Raspberry Pi's libcamera with Python bindings (10-20 min)
cd ~ && git clone https://github.com/raspberrypi/libcamera.git && cd libcamera
meson setup build --buildtype=release \
  -Dpipelines=rpi/vc4,rpi/pisp -Dipas=rpi/vc4,rpi/pisp \
  -Dv4l2=enabled -Dgstreamer=disabled -Dtest=false -Dlc-compliance=disabled \
  -Dcam=enabled -Dqcam=disabled -Ddocumentation=disabled -Dpycamera=enabled
ninja -C build && sudo ninja -C build install && sudo ldconfig
cam --list                                  # should list the ov5647

# 5. kmsxx (Picamera2 needs its pykms module to import)
cd ~ && git clone https://github.com/tomba/kmsxx.git && cd kmsxx
meson setup build -Dpykms=enabled
ninja -C build && sudo ninja -C build install && sudo ldconfig

# 6. tell Python where libcamera and pykms were installed
sudo mkdir -p /usr/local/lib/python3.12/dist-packages
echo /usr/local/lib/python3/dist-packages | sudo tee /usr/local/lib/python3.12/dist-packages/libcamera.pth
echo /usr/local/lib/aarch64-linux-gnu/python3.12/site-packages | sudo tee /usr/local/lib/python3.12/dist-packages/pykms.pth

# 7. Picamera2 (the numpy pin keeps pip from upgrading numpy, which would break ROS cv_bridge)
pip install --user --break-system-packages picamera2 \
  "numpy==$(python3 -c 'import numpy; print(numpy.__version__)')"

# 8. check
python3 -c "from picamera2 import Picamera2; print(Picamera2.global_camera_info())"
python3 ~/Baymax/scripts/test_arducam.py --no-lcd
```

## Python environment

Everything in the repo (the face and the rPPG heart-rate demo) runs in one conda
env, `baymax` (Python 3.13), on both the Mac and the Pi. Packages are listed in
`requirements/all.txt`; `environment.yml` builds the env from it.

```bash
conda env create -f environment.yml   # first time
conda env update -f environment.yml   # after editing requirements/all.txt
conda activate baymax
python run.py                          # the face
cd rPPg && python live_hr.py           # live heart rate (q to quit)
```

On the Pi, install [Miniforge](https://github.com/conda-forge/miniforge) first
(the Pi 5 is 64-bit ARM, which it supports). Note `scripts/baymax.service` still
runs the system `/usr/bin/python3`; point its `ExecStart` at the env's Python
(`~/miniforge3/envs/baymax/bin/python`) to use the env at boot.
