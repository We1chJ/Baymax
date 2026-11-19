"""Small maths helpers. Port of bloub's src/bot/math.ts."""
import math

TAU = math.pi * 2


def clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


def lerp(a, b, t):
    return a + (b - a) * t


# Transitions are exponential ease-outs (measured off the reference video).
def ease_out_cubic(t):
    return 1 - (1 - t) ** 3


def ease_in_out_cubic(t):
    return 4 * t**3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def ease_out_quint(t):
    return 1 - (1 - t) ** 5


def loop_noise(t, period, seed=0.0):
    """Smooth periodic noise, used for the slow gaze drift."""
    p = t / period * TAU
    return (
        0.55 * math.sin(p + seed)
        + 0.3 * math.sin(2 * p + seed * 1.7 + 1.1)
        + 0.15 * math.sin(3 * p + seed * 2.3 + 2.4)
    )


_M32 = 0xFFFFFFFF


def _imul(a, b):
    return (a * b) & _M32


def create_rng(seed):
    """Deterministic PRNG (mulberry32), bit-for-bit the same as the JS version."""
    a = seed & _M32

    def rng():
        nonlocal a
        a = (a + 0x6D2B79F5) & _M32
        t = _imul(a ^ (a >> 15), 1 | a)
        t = ((t + _imul(t ^ (t >> 7), 61 | t)) & _M32) ^ t
        return ((t ^ (t >> 14)) & _M32) / 4294967296

    return rng
