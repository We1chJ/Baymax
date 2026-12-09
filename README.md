# Baymax

**Things to talk about in the report**

- Comparison of the speech-to-text models: Vosk, Whisper (large-v3, base / base.en), Moonshine Tiny Streaming vs Small Streaming. Compare speed vs accuracy on the Pi.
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
