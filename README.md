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
