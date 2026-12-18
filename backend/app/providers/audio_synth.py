"""Original, procedurally generated music beds and sound effects (no licensing ambiguity:
they are synthesised on your machine). Upload licensed tracks to the music library for
anything more musical, and record the licence with each upload."""
from __future__ import annotations

import io
import wave

import numpy as np

SR = 48000


def to_wav_bytes(x: np.ndarray, sr: int = SR) -> bytes:
    x = np.clip(x, -1, 1)
    pcm = (x * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def ambient_bed(seconds: float, mood: str = "dark", seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    roots = {"dark": 55.0, "wonder": 65.41, "tense": 49.0, "bright": 73.42,
             "epic": 43.65, "mystery": 51.91, "calm": 61.74}
    f0 = roots.get(mood, 55.0)
    minor = mood in ("dark", "tense", "mystery", "epic")
    chord = [1, 1.5, 2, 2.4 if minor else 2.52, 3]
    x = np.zeros(n)
    for i, m in enumerate(chord):
        lfo = 1 + 0.003 * np.sin(2 * np.pi * (0.05 + 0.02 * i) * t + rng.uniform(0, 6))
        amp = (0.6 if i == 0 else 0.25) * (0.6 + 0.4 * np.sin(2 * np.pi * (0.03 + 0.01 * i) * t + i) ** 2)
        x += amp * np.sin(2 * np.pi * f0 * m * lfo * t)
    bpm = {"tense": 92, "epic": 64, "mystery": 76, "bright": 96, "calm": 0, "wonder": 0}.get(mood, 70)
    if bpm:  # heartbeat / drum pulse; calm and wonder beds stay open and still
        pulse_rate = bpm / 60
        env = np.exp(-((t * pulse_rate) % 1.0) * (6 if mood == "epic" else 9))
        x += (0.5 if mood == "epic" else 0.35) * env * np.sin(2 * np.pi * f0 / 2 * t)
    if mood in ("bright", "wonder", "calm"):  # slow high arpeggio for lighter moods
        notes = [4, 5, 6, 5]
        step = int(SR * (0.75 if mood == "bright" else 1.5))
        idx = (np.arange(n) // step) % len(notes)
        f_hi = f0 * np.array(notes, dtype=float)[idx]
        x += 0.08 * np.sin(2 * np.pi * f_hi * t) * np.exp(-((np.arange(n) % step) / step) * 3)
    noise = rng.normal(0, 1, n)
    k = 400
    noise = np.convolve(noise, np.ones(k) / k, mode="same")
    x += 0.8 * noise
    fade = int(min(2.0, seconds / 4) * SR)
    x[:fade] *= np.linspace(0, 1, fade)
    x[-fade:] *= np.linspace(1, 0, fade)
    return 0.5 * x / (np.max(np.abs(x)) + 1e-9)


def sfx(kind: str, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    if kind == "hit":
        t = np.arange(int(1.4 * SR)) / SR
        f = 60 * np.exp(-t * 3) + 30
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 3.5)
    elif kind == "riser":
        t = np.arange(int(1.8 * SR)) / SR
        x = rng.normal(0, 1, len(t)) * (t / t[-1]) ** 2
        x = np.convolve(x, np.ones(30) / 30, mode="same") * 3
        x += 0.3 * np.sin(2 * np.pi * (200 + 600 * t / t[-1]) * t) * (t / t[-1])
    elif kind == "whoosh":
        t = np.arange(int(0.7 * SR)) / SR
        env = np.sin(np.pi * t / t[-1]) ** 2
        x = np.convolve(rng.normal(0, 1, len(t)), np.ones(60) / 60, mode="same") * env * 4
    elif kind == "glitch":
        t = np.arange(int(0.45 * SR)) / SR
        x = np.sign(np.sin(2 * np.pi * 180 * t)) * (rng.random(len(t)) > 0.6) * 0.5
    elif kind == "tone":
        t = np.arange(int(1.5 * SR)) / SR
        x = 0.5 * np.sin(2 * np.pi * 880 * t) * np.exp(-t * 2.5)
    else:
        return np.zeros(1)
    return 0.8 * x / (np.max(np.abs(x)) + 1e-9)


def sfx_for(description: str) -> str | None:
    d = (description or "").lower()
    for key, kind in (("hit", "hit"), ("boom", "hit"), ("bass", "hit"), ("riser", "riser"), ("swell", "riser"),
                      ("whoosh", "whoosh"), ("swoosh", "whoosh"), ("glitch", "glitch"), ("stutter", "glitch"),
                      ("tone", "tone"), ("ding", "tone"), ("chime", "tone")):
        if key in d:
            return kind
    return None
