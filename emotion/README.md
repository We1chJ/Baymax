# Emotion

Live mood from the camera, standalone so it can be tested on its own.

```
camera -> face crop (OpenCV) -> HSEmotion: 8 emotion scores -> average over 2 s -> mood
```

| Mood | Emotions | Baymax expression (with `--send`) |
|---|---|---|
| happy | Happiness | `happy` |
| calm | Neutral | `attentive` |
| surprised | Surprise | `surprised` |
| down | Sadness, Fear | `sad` |
| upset | Anger, Disgust, Contempt | `unimpressed` |
| away | no face for 10 s | `state sleep` |

## Run on the Mac

```bash
conda activate baymax
pip install -r emotion/requirements.txt   # once
cd emotion && python live_emotion.py      # q to quit
```

The first run downloads the model (~16 MB) to `~/.hsemotion`. If the camera won't open,
allow camera access for your terminal app in System Settings > Privacy & Security > Camera.

To drive the face too, run it in another terminal and add `--send`:

```bash
python run.py                              # terminal 1, repo root
cd emotion && python live_emotion.py --send   # terminal 2
```

Tuning knobs are at the top of `live_emotion.py` (`SMOOTH_SEC`, `MIN_SCORE`, `HOLD_SEC`, `AWAY_SEC`).
