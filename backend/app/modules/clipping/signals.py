"""Raw signals extracted from a long source video for the Clipping Studio.

transcribe()     local faster-whisper (word timestamps + VAD), no API cost
audio_energy()   loudness envelope, robust z-scores, onsets (reactions) and silences
visual_scan()    one ffmpeg decode pass at 2 fps: scene cuts, motion, faces (+ lip activity), motion centroid

Everything runs locally on CPU. Progress callbacks report (fraction, message).
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Callable

import numpy as np

from ...config import DATA_DIR
from ...services import media

SR = 16000
HOP = 0.1  # seconds per energy frame
VISION_FPS = 2.0
VISION_W = 320

Progress = Callable[[float, str], None]


def _noop(_f: float, _m: str) -> None:
    pass


# ---------------------------------------------------------------- probing
def probe(path: Path) -> dict:
    """Duration / stream info via PyAV, display size via a decoded (auto-rotated) frame."""
    import av

    with av.open(str(path)) as c:
        v = next((s for s in c.streams if s.type == "video"), None)
        a = next((s for s in c.streams if s.type == "audio"), None)
        if v is None:
            raise ValueError("No video stream found in this file")
        dur = float(c.duration / 1_000_000) if c.duration else (float(v.duration * v.time_base) if v.duration else None)
        fps = float(v.average_rate) if v.average_rate else 30.0
        vcodec = v.codec_context.name
        acodec = a.codec_context.name if a is not None else None
    return {"duration_s": dur, "fps": round(fps, 3), "has_audio": a is not None,
            "video_codec": vcodec, "audio_codec": acodec}


def thumbnail(src: Path, at: float, out: Path) -> tuple[int, int]:
    media.run_ffmpeg(["-ss", f"{max(0.0, at):.2f}", "-i", str(src), "-frames:v", "1", "-vf", "scale='min(720,iw)':-2",
                      "-q:v", "3", str(out)])
    from PIL import Image

    # display dimensions after rotation metadata is applied
    p = subprocess.run([media.ffmpeg_exe(), "-hide_banner", "-ss", f"{max(0.0, at):.2f}", "-i", str(src), "-frames:v", "1",
                        "-f", "rawvideo", "-pix_fmt", "gray", "-vf", "scale=iw:ih", "-"],
                       capture_output=True, timeout=120)
    m = re.search(rb"Stream #0:\d+.*?Video: rawvideo.*?, (\d{2,5})x(\d{2,5})", p.stderr)
    if m:
        return int(m.group(1)), int(m.group(2))
    with Image.open(out) as im:
        return im.size


# ---------------------------------------------------------------- audio
def load_audio(src: Path) -> np.ndarray:
    p = subprocess.run([media.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-i", str(src), "-vn", "-ac", "1",
                        "-ar", str(SR), "-f", "s16le", "-"], capture_output=True, timeout=3600)
    if p.returncode != 0:
        raise RuntimeError(f"Could not decode audio: {p.stderr[-400:].decode(errors='replace')}")
    return np.frombuffer(p.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def audio_energy(audio: np.ndarray) -> dict:
    hop = int(SR * HOP)
    n = len(audio) // hop
    if n == 0:
        return {"hop": HOP, "db": [], "z": [], "onsets": [], "silences": [], "median_db": None}
    frames = audio[: n * hop].reshape(n, hop)
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-10)
    db = 20 * np.log10(rms + 1e-9)
    voiced = db[db > np.percentile(db, 20)] if n > 10 else db
    med = float(np.median(voiced))
    mad = float(np.median(np.abs(voiced - med))) or 3.0
    z = (db - med) / (1.4826 * mad)
    # onsets: loudness jumps well above the preceding 2 s (laughter, applause, raised voice, impacts)
    onsets = []
    k = int(2.0 / HOP)
    smooth = np.convolve(db, np.ones(3) / 3, mode="same")
    silent_thr = med - 14
    for i in range(k, n):
        win = smooth[i - k:i]
        voiced = win[win > silent_thr]
        if len(voiced) < 0.6 * k:  # speech resuming after a pause is not a reaction
            continue
        if smooth[i] - np.median(voiced) > 7 and smooth[i] > med + 5 and (not onsets or i * HOP - onsets[-1] > 1.5):
            onsets.append(round(i * HOP, 2))
    # silences: runs well below the speech level
    thr = med - 14
    silences, start = [], None
    for i, d in enumerate(smooth):
        if d < thr and start is None:
            start = i
        elif d >= thr and start is not None:
            if (i - start) * HOP >= 0.35:
                silences.append([round(start * HOP, 2), round(i * HOP, 2)])
            start = None
    if start is not None and (n - start) * HOP >= 0.35:
        silences.append([round(start * HOP, 2), round(n * HOP, 2)])
    bursts = noise_bursts(audio, db, med)
    return {"hop": HOP, "db": [round(float(x), 1) for x in db], "z": [round(float(x), 2) for x in z],
            "onsets": onsets, "silences": silences, "median_db": round(med, 1), "bursts": bursts}


def noise_bursts(audio: np.ndarray, db: np.ndarray, med: float) -> list[float]:
    """Applause / crowd-noise-like bursts: >=0.5 s of loud, spectrally flat (noise-like) audio."""
    hop = int(SR * HOP)
    n = min(len(db), len(audio) // hop)
    flat = np.zeros(n, dtype=np.float32)
    for c0 in range(0, n, 4000):
        c1 = min(n, c0 + 4000)
        fr = audio[c0 * hop:c1 * hop].reshape(c1 - c0, hop) * np.hanning(hop)
        p = np.abs(np.fft.rfft(fr, axis=1))[:, 8:] ** 2 + 1e-12
        flat[c0:c1] = np.exp(np.mean(np.log(p), axis=1)) / np.mean(p, axis=1)
    hit = (flat > 0.3) & (db[:n] > med - 8)
    out, run = [], 0
    for i, h in enumerate(hit):
        run = run + 1 if h else 0
        if run == 5 and (not out or i * HOP - out[-1] > 2.0):
            out.append(round((i - 4) * HOP, 2))
    return out


# ---------------------------------------------------------------- transcription
def whisper_model_path(name: str) -> Path | None:
    p = DATA_DIR / "models" / f"faster-whisper-{name}"
    return p if (p / "model.bin").exists() else None


_whisper_cache: dict = {}

NON_SPEECH = re.compile(r"[\[\(](laugh\w*|applause|music|cheer\w*|crowd\w*)[\]\)]", re.I)


def transcribe(audio: np.ndarray, model_name: str, progress: Progress = _noop) -> dict:
    from faster_whisper import WhisperModel

    path = whisper_model_path(model_name)
    if not path:
        raise FileNotFoundError(f"Whisper model '{model_name}' is not installed in backend/data/models")
    if model_name not in _whisper_cache:
        _whisper_cache[model_name] = WhisperModel(str(path), device="cpu", compute_type="int8",
                                                  cpu_threads=max(2, (os.cpu_count() or 4) - 1))
    model = _whisper_cache[model_name]
    total = len(audio) / SR
    segments, info = model.transcribe(audio, language="en" if model_name.endswith(".en") else None,
                                      word_timestamps=True, vad_filter=True,
                                      vad_parameters={"min_silence_duration_ms": 400},
                                      condition_on_previous_text=False, beam_size=1,
                                      initial_prompt="Umm, so, uh, I mean, like, hmm... Okay, so, um, here's the thing.")
    words, events = [], []
    for seg in segments:
        for m in NON_SPEECH.finditer(seg.text or ""):
            events.append({"t": round(seg.start, 2), "kind": m.group(1).lower()[:8]})
        for w in seg.words or []:
            txt = w.word.strip()
            if not txt:
                continue
            words.append({"w": txt, "s": round(w.start, 3), "e": round(w.end, 3), "p": round(w.probability, 3)})
        if total:
            progress(min(0.999, seg.end / total), f"Transcribing {seg.end / 60:.1f} / {total / 60:.1f} min")
    return {"engine": f"faster-whisper {model_name} (local)", "language": getattr(info, "language", "en"),
            "words": words, "events": events}


# ---------------------------------------------------------------- vision
_face_cascade = None


def _faces(gray: np.ndarray) -> list:
    global _face_cascade
    import cv2

    if _face_cascade is None:
        _face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    eq = cv2.equalizeHist(gray)
    found = _face_cascade.detectMultiScale(eq, scaleFactor=1.12, minNeighbors=6, minSize=(14, 14))
    return [tuple(int(v) for v in f) for f in found]


def visual_scan(src: Path, duration: float, progress: Progress = _noop) -> dict:
    """Single decode pass at VISION_FPS on a small grayscale proxy."""
    import cv2

    # Probe proxy size first (keeps aspect ratio, even height).
    cmd = [media.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-i", str(src), "-an", "-vf",
           f"fps={VISION_FPS},scale={VISION_W}:-2", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    probe_p = subprocess.run([media.ffmpeg_exe(), "-hide_banner", "-i", str(src), "-frames:v", "1", "-vf",
                              f"scale={VISION_W}:-2", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                             capture_output=True, timeout=120)
    h = len(probe_p.stdout) // VISION_W if probe_p.stdout else 0
    if h <= 0:
        raise RuntimeError("Could not decode video frames for analysis")
    fsize = VISION_W * h
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=fsize * 8)
    samples, cuts, prev, prev_hist, i = [], [], None, None, 0
    try:
        while True:
            buf = proc.stdout.read(fsize)
            if not buf or len(buf) < fsize:
                break
            g = np.frombuffer(buf, dtype=np.uint8).reshape(h, VISION_W)
            t = round(i / VISION_FPS, 2)
            hist = cv2.calcHist([g], [0], None, [32], [0, 256]).ravel()
            hist /= hist.sum() + 1e-9
            motion, mcx = 0.0, None
            if prev is not None:
                diff = cv2.absdiff(g, prev)
                motion = float(diff.mean()) / 255.0
                m = cv2.moments((diff > 25).astype(np.uint8))
                if m["m00"] > 50:
                    mcx = round(m["m10"] / m["m00"] / VISION_W, 3)
                if prev_hist is not None and 0.5 * float(np.abs(hist - prev_hist).sum()) > 0.42:
                    cuts.append(t)
            faces = []
            for (x, y, fw, fh) in _faces(g):
                act = 0.0
                if prev is not None:  # lip/jaw activity: motion in the lower third of the face box
                    y0, y1 = y + int(fh * 0.62), min(h, y + fh)
                    act = float(cv2.absdiff(g[y0:y1, x:x + fw], prev[y0:y1, x:x + fw]).mean()) / 255.0
                faces.append([round((x + fw / 2) / VISION_W, 3), round((y + fh / 2) / h, 3),
                              round(fw / VISION_W, 3), round(act, 4)])
            samples.append({"t": t, "m": round(motion, 4), "mcx": mcx, "f": faces})
            prev, prev_hist = g, hist
            i += 1
            if i % 40 == 0 and duration:
                progress(min(0.999, t / duration), f"Scanning visuals {t / 60:.1f} / {duration / 60:.1f} min")
    finally:
        proc.stdout.close()
        proc.wait(timeout=60)
    face_frames = sum(1 for s in samples if s["f"])
    return {"fps": VISION_FPS, "proxy": [VISION_W, h], "samples": samples, "scene_cuts": cuts,
            "face_ratio": round(face_frames / max(1, len(samples)), 3),
            "mean_motion": round(float(np.mean([s["m"] for s in samples])) if samples else 0.0, 4)}
