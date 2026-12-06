# mmWave

Reads the Seeed MR60BHA2 60GHz mmWave kit (radar + XIAO ESP32C6) over USB, standalone.

**Wiring:** one USB-C data cable from the **XIAO's** USB-C port to the Pi (or Mac).
Leave the radar board's own USB-C port empty; it is power only.

It prints one line per second:

```
[15:20:49] presence= ON  people=  1  distance=    0.82  heart=      72  breath=      15
```

Readings come from the kit's stock ESPHome firmware, which logs them over USB.
Heart and breath rate only appear within about 1.5 m, with the person fairly still.

## Run

On the Pi:

```bash
sudo apt install -y python3-serial      # once
python3 mmwave/read_mmwave.py           # Ctrl+C to quit
python3 mmwave/read_mmwave.py --raw     # also show every line the sensor sends
```

On the Mac (`baymax` conda env):

```bash
pip install -r mmwave/requirements.txt  # once
python mmwave/read_mmwave.py
```

If it keeps saying "No readings yet", run with `--raw`. If there are no `'...': Sending state ...`
lines, the firmware isn't logging readings over USB and the XIAO needs a USB sketch instead.
