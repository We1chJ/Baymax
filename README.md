# Baymax

A cute animated face for a Raspberry Pi 5 with a 3.5" SPI LCD (MPI3501, 480×320).

The face engine is a Python port of [bloub](https://github.com/jeremy-prt/bloub)
(MIT, see `LICENSE-bloub`). It runs entirely on the Pi:
plain Python, Pillow and NumPy, no browser, no Node, no internet.

## Setup

2. Turn on Jack's hotspot phone as the network (Welch).
1. Power up Rasp Pi, and connect to the hotspot on the computer too
3. On the computer, run `ssh baymax@baymax.local`

## Try it on the Mac

```bash
python3 run.py
```

Window keys: **←/→** state, **e** expression, **s** shape, **c** colour, **q** quit.

Pick the look from the command line:

```bash
python3 run.py --state idle --shape pebble --color ink --expression shy
python3 run.py --cycle                # play through every state
python3 run.py --paper "#101014"      # dark background
```
