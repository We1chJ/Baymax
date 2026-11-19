# Baymax

A cute animated face for a Raspberry Pi 5 with a 3.5" SPI LCD (MPI3501, 480×320).

The face engine is a Python port of [bloub](https://github.com/jeremy-prt/bloub)
(MIT, see `LICENSE-bloub`). It runs entirely on the Pi:
plain Python, Pillow and NumPy, no browser, no Node, no internet.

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

Change a running face from another terminal:

```bash
python3 run.py --send "state wink"
python3 run.py --send "shape cloud"
python3 run.py --send "color blue"
python3 run.py --send "expression happy"
```

| Option | Choices |
|---|---|
| state | idle, thinking, wink, wide, notify, exclaim, sleep, egg, hexagon |
| shape | circle, pebble, squircle, capsule, triangle, hexagon, cloud, droplet |
| color | ink, brown, red, orange, amber, green, turquoise, blue, purple, pink, grey, cream, or `#rrggbb` |
| expression | neutral, attentive, surprised, excited, happy, laughing, angry, sad, scared, suspicious, confused, curious, proud, shy, unimpressed, sleepy (applies to idle) |

Shapes only replace the body on idle, wink, wide and notify. Expressions only apply to idle, the same as in bloub.

## Run it on the Pi

1. Copy the project (from the Mac):
   ```bash
   rsync -av --exclude .git ./ baymax@baymax.local:~/Baymax/
   ```
2. On the Pi, install the libraries:
   ```bash
   sudo apt install -y python3-pil python3-numpy
   ```
3. Try it once by hand. Stop the login prompt first so it doesn't draw over the face:
   ```bash
   sudo systemctl stop getty@tty1
   python3 ~/Baymax/run.py
   ```
   It picks the LCD (`/dev/fb0`) automatically. Press Ctrl+C to stop.
4. Start it on every boot:
   ```bash
   sudo cp ~/Baymax/scripts/baymax.service /etc/systemd/system/
   sudo systemctl enable --now baymax
   ```
   Commands still work over SSH: `python3 ~/Baymax/run.py --send "state wink"`.

## Layout

| File | What it does |
|---|---|
| `baymax/mathutil.py` | easing curves, loop noise, deterministic random |
| `baymax/face.py` | eyes on a sphere, blink schedule, idle gaze drift |
| `baymax/shape.py` | body silhouettes as 64 radii, morphing, eye capsules |
| `baymax/profiles.py` | measured egg/hexagon/triangle profiles |
| `baymax/skins.py` | the 8 shapes and 12 colours |
| `baymax/expressions.py` | the 16 resting expressions |
| `baymax/states.py` | the animated states |
| `baymax/engine.py` | `sample(t)`: the whole face at time t |
| `baymax/render.py` | draws a frame with Pillow (eyes are holes in the body) |
| `baymax/outputs.py` | Mac window, or the Pi framebuffer (sends only changed rows) |
| `baymax/app.py` | settings and commands |
| `run.py` | entry point |
| `tests/test_parity.py` | checks the port against frames recorded from bloub (`python3 tests/test_parity.py`) |

## Not ported (yet)

- The states alert, play, orbit, burst and comet. They need bloub's rings and particles (`decor.ts`).
- Mouse/camera gaze following (`Look` in bloub's engine).
- bloub's `eyefit` table, which nudges the eyes inward on non-circle shapes. On narrow
  shapes the eyes can clip a little at the edge.
- The tiny body drift and breath are off by default, so only the eyes redraw on the LCD.
  Turn them on with `--breathe`.
