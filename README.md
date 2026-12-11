# Baymax

All the important code is in the [HealthBot/](HealthBot/) directory (the ROS package: nodes in
`HealthBot/HealthBot/`, launch file in `HealthBot/launch/`).

## Handy commands

Run these on the Pi (`ssh baymax@<pi-ip>`). Every new terminal needs the two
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
http://<pi-ip>:8080/stream?topic=/camera/image_raw&qos_profile=sensor_data
http://<pi-ip>:8080/stream?topic=/camera/face&qos_profile=sensor_data
```

**Replace `<pi-ip>` with your Pi's IP address.** The LCD shows the IP at boot,
or run `hostname -I` on the Pi.

If `ros2 bag record` rejects `-x`, your ROS version may call it `--exclude-regex`;
check `ros2 bag record -h`.

## How to connect

### Physical wiring (do these steps in this exact order)

Follow these steps in this exact order. If you skip or reorder them, things can fail
in ways that are hard to trace.

1. **Power the Pi.** Connect the Raspberry Pi's USB-C port to a power source.
   Anything that gives steady power to the Pi alone is enough (mobile power banks
   work). The Pi only powers the sensors, not anything that makes sound; the
   speaker gets its power through the ESP32 side.

2. **Connect the mmWave sensor to the Pi.** Run a cable from the USB-C port on the
   mmWave's Seeed XIAO board to one of the Pi's USB-A ports. Use the XIAO's own
   port, since that one carries both data and power. **Use a data cable, not a
   charge-only cable.**

3. **Power the speaker.** Plug the speaker's power cable into a power supply that
   gives steady power and enough of it. 5 V 3 A has been tested and works well.
   - **Don't use a mobile power bank here.** Most power banks go into idle mode
     after a few seconds without a large current draw. The speaker then can't play
     loud or clear sound, and the ESP32 has no good way to draw extra current to
     keep the power bank awake.
   - What works: a wall outlet, for example through an Apple power brick.
   - **How to check:** when the HealthBot nodes start on the Pi, the speaker plays
     a beep. If the beep isn't clear and sharp, something is wrong with the
     speaker's power.

4. **Connect the ESP32 to the Pi.** Run a cable from the ESP32's USB-C port to one
   of the Pi's USB-A ports. **Use a data cable:** this one cable carries the data
   between the Pi and the ESP32 and also powers the ESP32. The ESP32 alone draws
   little power (unlike the speaker), so the Pi's USB-A port is enough.
   - **Use the left USB-C port on the ESP32, the one labeled COM.** That's the port
     the Pi recognizes for sending data.
   - If you use the wrong port, the log shows this warning when the nodes start:
     `cannot open /dev/serial/by-id/usb-Espressif_USB_JTAG_serial_debug_unit_1C:DB:D4:78:62:64-if00`

### Software setup

1. Power up the Pi and connect it to the Olin Robotics Wi-Fi.
2. On the computer, connect to Olin Robotics too.
3. **Check the Pi's IP address on its LCD.** A little while after the Pi boots,
   the LCD shows the IP address it's on. **Check it every time**: the router can
   give the Pi a different address after each boot. (On a brand-new Pi the LCD
   doesn't show the IP until [Setup from scratch](#setup-from-scratch) is done;
   until then, plug a keyboard into the Pi and run `hostname -I`.)
4. Run `ssh baymax@<pi-ip>`, replacing `<pi-ip>` with the IP from the LCD. Don't
   use `.local`, because multicast doesn't work on that network. Use the same IP
   everywhere else this README shows `<pi-ip>`, such as the stream URLs.
   If it asks for a password, the password is `baymax`.
5. On the Pi, pull the latest code, build it, and source it:

   ```bash
   cd ~/Baymax
   git pull
   source /opt/ros/jazzy/setup.bash
   colcon build --packages-select HealthBot --symlink-install
   source ~/Baymax/install/setup.bash
   ```

6. Run the launch file, which starts everything (Ctrl+C stops it all):

   ```bash
   ros2 launch HealthBot healthbot.launch.py
   ```

   Or run anything else from [Handy commands](#handy-commands), such as a single
   node with `ros2 run HealthBot <node>`.

## Setup from scratch

Setup for a brand-new Raspberry Pi. A Pi that's already set up doesn't
need any of this; just follow [How to connect](#how-to-connect).

### Flash the SD card

In Raspberry Pi Imager pick Device **Raspberry Pi 5**, then OS **Other general-purpose
OS → Ubuntu → Ubuntu Server 24.04 LTS (64-bit)**. Not Desktop, not a newer Ubuntu,
not Raspberry Pi OS: ROS 2 Jazzy only has packages for Ubuntu 24.04. In Edit
settings set hostname `baymax`, user `baymax`, the Olin Robotics Wi-Fi (country US),
and turn SSH on.

### First boot and apt sources

```bash
# on the Mac, if you'd connected to an older install before (host key changed)
ssh-keygen -R <pi-ip>

# on the Pi: first boot runs automatic updates that lock apt; wait until this prints nothing
pgrep -a unattended-upgr

# the image only lists "noble"; without updates/backports, ROS installs fail with "held broken packages"
sudo sed -i 's/^Suites: noble$/Suites: noble noble-updates noble-backports/' /etc/apt/sources.list.d/ubuntu.sources
sudo apt update && sudo apt upgrade -y
```

### ROS 2 Jazzy

```bash
sudo apt install -y software-properties-common curl git
sudo add-apt-repository -y universe
ROS_APT_SOURCE_VERSION=$(curl -s https://api.github.com/repos/ros-infrastructure/ros-apt-source/releases/latest | grep -F tag_name | awk -F\" '{print $4}')
curl -L -o /tmp/ros2-apt-source.deb "https://github.com/ros-infrastructure/ros-apt-source/releases/download/${ROS_APT_SOURCE_VERSION}/ros2-apt-source_${ROS_APT_SOURCE_VERSION}.noble_all.deb"
sudo dpkg -i /tmp/ros2-apt-source.deb
sudo apt update
sudo apt install -y ros-jazzy-ros-base ros-jazzy-cv-bridge python3-colcon-common-extensions
```

### Code and USB serial access

```bash
git clone https://github.com/We1chJ/Baymax.git ~/Baymax

# let baymax open /dev/ttyACM* (mmWave and ESP32), then log out and back in
sudo usermod -aG dialout baymax
sudo apt install -y python3-serial

# keep ModemManager from probing (and resetting) the ESP32 boards
echo 'ATTRS{idVendor}=="303a", ENV{ID_MM_DEVICE_IGNORE}="1"' | sudo tee /etc/udev/rules.d/99-esp32-no-modemmanager.rules
sudo udevadm control --reload-rules
```

Then build it as in [How to connect](#how-to-connect) step 5.

### LCD screen

The LCD (MPI3501, 3.5" SPI) only starts at boot, so plug it (and the camera) in with
the Pi off.

```bash
echo 'dtoverlay=piscreen,speed=16000000' | sudo tee -a /boot/firmware/config.txt
sudo apt install -y python3-pil python3-numpy   # the face runs on the system Python
sudo reboot
ls /dev/fb0                                     # after reboot: should exist
```

### Face and IP address on the LCD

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

### Web video server

```bash
sudo apt install -y ros-jazzy-web-video-server
```

### Camera on the Pi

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

### Python packages for the nodes

The nodes and the face run on the Pi's system Python 3.12; there is no conda env.
The pip packages are listed in [requirements.txt](requirements.txt). It pins numpy to
the apt version: if pip upgrades it to 2.x, cv_bridge, OpenCV and SciPy break.

```bash
sudo apt install -y python3-scipy python3-opencv opencv-data python3-pil
pip install --user --break-system-packages -r ~/Baymax/requirements.txt
# --no-deps: hsemotion-onnx's dependencies would pull in pip OpenCV and numpy 2
pip install --user --break-system-packages --no-deps hsemotion-onnx "ml_dtypes==0.5.4"
```

- The first run of the emotion node and FSM downloads models (`~/.hsemotion`,
  `~/.cache/moonshine_voice`), so it needs internet. The Piper voice is already in
  the repo (`HealthBot/HealthBot/test_tts/`).
- The Pi's internet can be too slow for pip. If downloads time out, run
  `pip download -r requirements.txt -d <folder>` on the Mac, copy the folder over,
  and install with `pip install --user --break-system-packages --no-index --find-links <folder> -r ~/Baymax/requirements.txt`.
  On the Mac, add `--platform manylinux2014_aarch64 --python-version 3.12 --only-binary=:all:`
  so it downloads the Pi's versions.

### Firmware (Arduino IDE, on the computer)

- **ESP32-S3** (`HealthBot/HealthBot/esp32_mic_stream/esp32_mic_stream.ino`):
  - Board ESP32S3 Dev Module, USB CDC On Boot **Enabled**, USB Mode **Hardware CDC
    and JTAG**, Flash Size 16MB, PSRAM OPI PSRAM.
  - Library: SparkFun Bio Sensor Hub.
  - If the upload fails, hold BOOT, tap RESET, release BOOT, and upload again.
  - The PPG MFIO wire goes to GPIO 15. GPIO 19 and 20 are the USB data lines.
- **mmWave XIAO** (`HealthBot/HealthBot/mmWave60GHz/mmWave_test60GHz_copy.ino`):
  library Seeed_Arduino_mmWave.

### USB serial IDs for new boards

The launch file finds each board by its serial number (`PORTS` in
`HealthBot/launch/healthbot.launch.py`). If you swap in a different ESP32 or XIAO,
run `ls -l /dev/serial/by-id/` and update `PORTS`. Both boards are named
`usb-Espressif_USB_JTAG_serial_debug_unit_<id>-if00`, so unplug one to tell them apart.

### Known problems and fixes

**Network and SSH**
- SSH times out or says "Host is down": the Pi's IP changed, or it hasn't joined
  Wi-Fi yet. Wait 1-2 min and read the IP off the LCD again.
- "REMOTE HOST IDENTIFICATION HAS CHANGED" after reflashing: run `ssh-keygen -R <pi-ip>` on the Mac.
- SSH fails only in iTerm ("Undefined error: 0"): on the Mac, go to System
  Settings → Privacy & Security → Local Network, turn on iTerm, then quit and reopen it.
- pip or model downloads time out on the Pi: download them on the Mac and copy them
  over (see [Python packages for the nodes](#python-packages-for-the-nodes)).

**Install and build**
- apt says "Could not get lock" right after first boot: automatic updates are running. Wait.
- `colcon: command not found`, or no `ros-jazzy-*` packages: the Pi isn't on Ubuntu
  24.04. Reflash it.
- `ros2 launch` can't find `healthbot.launch.py`, or `ros2 run` says "No executable
  found": do a clean rebuild with `rm -rf ~/Baymax/build/HealthBot ~/Baymax/install/HealthBot`,
  then build again.
- colcon prints `No module named torch` (from `rPPg/`): harmless. The build still succeeds.
- `ros2 topic echo` says "Unknown topic": add `--no-daemon`.
- cv2 or SciPy errors with "compiled against NumPy 2.0": pip put numpy 2.x in
  `~/.local`. Remove it with `pip uninstall --break-system-packages numpy`.
- onnxruntime warns "GPU device discovery failed": harmless on the Pi.

**LCD and camera**
- LCD all white: it was plugged in while the Pi was on. Power off, seat it fully on
  the pins, then boot.
- `/etc/issue` shows `IP: {wlan0}`: the backslash got lost. Use the `printf` line exactly as written.
- `cam --list` shows no camera, or `dmesg` has `ov5647 ... -121`: the ribbon cable
  isn't seated. Power off, reseat both ends, then boot.
- "Permission denied" on `/dev/video0`: the user isn't in the `video` group (see Camera on the Pi).
- Browser stream is blank: the URL needs `&qos_profile=sensor_data` on the end.
- The emotion node fails with "INVALID_PROTOBUF": the model download got cut off.
  Delete `~/.hsemotion/*.onnx` and run it again with internet.

**mmWave and ESP32**
- "Permission denied" on `/dev/ttyACM*`: the user isn't in the `dialout` group.
- mmwave node: "No mmWave port found" or "could not open port": the cable is in the
  radar board's USB-C (power only) instead of the XIAO's, or it's a new board (see
  [USB serial IDs](#usb-serial-ids-for-new-boards)).
- ESP32 not found: run `lsusb`. You should see two `303a:1001 Espressif` lines (ESP32
  and XIAO) and no `1a86:55d3 QinHeng` line. A QinHeng line means the ESP32 is in
  its other USB-C port, which carries no data. Move it.
- FSM prints "Saying:" but the speaker is silent (the mic still works): the ESP32
  stopped taking speaker audio. The log says to unplug and replug it. Do that, then
  relaunch.
- The ESP32 beeps on every launch: it restarts whenever its port is opened. This is normal.
- Speaker is quiet or the volume pulses: speaker power (see [Physical wiring](#physical-wiring-do-these-steps-in-this-exact-order) step 3).
- `dmesg` shows "Undervoltage detected": the Pi's power supply is too weak. Use the
  official 27 W (5 V 5 A) supply.

**Readings**
- PPG says no finger for the first 20-30 s: normal warm-up.
- rPPG publishes nothing: it needs about 6 s of your face in view continuously.
- mmWave heart rate is ignored or about 20 BPM high: sit 60-100 cm from the radar,
  aimed at your chest. FSM ignores it under 40 cm.
