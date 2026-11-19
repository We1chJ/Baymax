"""Resting expressions (the Studio's "face"). Port of bloub's src/bot/expressions.ts.

An expression is a head orientation, an eye spacing, and the size/tilt of each eye.
It only applies to the idle state, like in bloub.
"""
from .face import EYE_H, EYE_SPLIT, EYE_W, REST_GAZE
from .mathutil import lerp


def eye(w, h, tilt=0.0, open_=1.0):
    return {"w": w, "h": h, "tilt": tilt, "open": open_}


def pair(w, h, tilt=0.0, open_=1.0):
    """Both eyes the same, with mirrored tilts."""
    return [eye(w, h, tilt, open_), eye(w, h, -tilt, open_)]


def _gaze(yaw, pitch, roll):
    return {"yaw": yaw, "pitch": pitch, "roll": roll}


# English names match the Grok Bots Studio; bloub's French id is in the comment.
EXPRESSIONS = {
    "neutral": (dict(REST_GAZE), EYE_SPLIT, [eye(EYE_W, EYE_H), eye(EYE_W, EYE_H)]),  # neutre
    "attentive": (_gaze(4, 5, -4), 16, pair(0.21, 0.44)),  # attentif
    "surprised": (_gaze(3, -3, 0), 19, pair(0.45, 0.47)),  # surpris
    "excited": (_gaze(6, -14, 0), 19.5, pair(0.4, 0.56, -10)),  # excite
    "happy": (_gaze(5, 9, 0), 17, pair(0.27, 0.17, 14)),  # heureux
    "laughing": (_gaze(4, 14, 0), 18, pair(0.34, 0.13, 20)),  # hilare
    "angry": (_gaze(3, 7, 0), 17, pair(0.34, 0.15, 30)),  # colere
    "sad": (_gaze(3, -13, 0), 16, pair(0.22, 0.4, -28)),  # triste
    "scared": (_gaze(2, -20, 0), 20.5, pair(0.4, 0.6)),  # effraye
    "suspicious": (_gaze(12, 6, -6), 16, [eye(0.21, 0.4), eye(0.22, 0.15)]),  # mefiant
    "confused": (_gaze(-14, 3, 8), 16.5, [eye(0.2, 0.44, -18), eye(0.28, 0.17, 14)]),  # confus
    "curious": (_gaze(16, -9, -15), 16.5, [eye(0.24, 0.46, -8), eye(0.2, 0.38, -8)]),  # curieux
    "proud": (_gaze(5, 17, 0), 17, pair(0.3, 0.15, 18)),  # fier
    "shy": (_gaze(-19, -14, -7), 14, pair(0.17, 0.3)),  # timide
    "unimpressed": (_gaze(-22, 2, 0), 16, pair(0.3, 0.12)),  # blase
    "sleepy": (_gaze(6, -9, -3), 16, pair(0.2, 0.42, 0, 0.42)),  # somnolent
}

_FR = {
    "neutre": "neutral", "attentif": "attentive", "surpris": "surprised", "excite": "excited",
    "heureux": "happy", "hilare": "laughing", "colere": "angry", "triste": "sad", "effraye": "scared",
    "mefiant": "suspicious", "confus": "confused", "curieux": "curious", "fier": "proud",
    "timide": "shy", "blase": "unimpressed", "somnolent": "sleepy",
}


def expression(name):
    """Expression by name -> {'id', 'gaze', 'split', 'eyes'} (fresh copy)."""
    name = _FR.get(name, name)
    if name not in EXPRESSIONS:
        raise ValueError(f"unknown expression {name!r}; choose from {', '.join(EXPRESSIONS)}")
    gaze, split, eyes = EXPRESSIONS[name]
    return {"id": name, "gaze": dict(gaze), "split": split, "eyes": [dict(e) for e in eyes]}


def lerp_eye(a, b, t):
    return {k: lerp(a.get(k, 0.0), b.get(k, 0.0), t) for k in ("w", "h", "tilt", "open")}


def blend_expression(a, b, t):
    return {
        "id": b["id"],
        "gaze": {k: lerp(a["gaze"][k], b["gaze"][k], t) for k in ("yaw", "pitch", "roll")},
        "split": lerp(a["split"], b["split"], t),
        "eyes": [lerp_eye(a["eyes"][0], b["eyes"][0], t), lerp_eye(a["eyes"][1], b["eyes"][1], t)],
    }
