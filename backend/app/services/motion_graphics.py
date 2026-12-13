"""Local motion-graphics engine (free): animated 1080x1920 clips rendered frame-by-frame with PIL/numpy
and piped straight into FFmpeg.

Graphic types (chosen by the storyboard):
  kinetic_text : key phrase builds word by word with scale-pop and accent colour
  stat         : big number/year reveal (counts up when it is a plain number) + label
  split        : two-panel comparison sliding in from both sides ("MIRROR" vs "PHOTO")
  globe3d      : rotating 3D particle sphere/torus with depth shading + label (true 3D projection)
  title        : letter-spaced title reveal with a light sweep
All output is original (no third-party assets), brand palette, no logos.
"""
from __future__ import annotations

import math
import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .media import ffmpeg_exe

W, H = 1080, 1920
BG = (7, 7, 11)
PANEL = (27, 27, 47)
VIOLET = (124, 92, 255)
TEAL = (0, 224, 198)
CREAM = (245, 241, 232)
FONT_DIR = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
GRAPHIC_TYPES = ("kinetic_text", "stat", "split", "globe3d", "title")


@lru_cache(maxsize=64)
def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    for cand in (name, "arialbd.ttf", "arial.ttf"):
        p = FONT_DIR / cand
        if p.exists():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default(size=size)


def _ease(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


def _back(t: float) -> float:  # ease-out-back (overshoot pop)
    t = min(1.0, max(0.0, t))
    c = 1.70158
    return 1 + (c + 1) * (t - 1) ** 3 + c * (t - 1) ** 2


@lru_cache(maxsize=4)
def _background(seed: int) -> np.ndarray:
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    rng = np.random.default_rng(seed)
    cx, cy = W * rng.uniform(0.3, 0.7), H * rng.uniform(0.25, 0.45)
    d = np.sqrt((x - cx) ** 2 + ((y - cy) * 0.8) ** 2) / H
    glow = np.exp(-(d / 0.42) ** 2)[..., None]
    base = np.array(BG, np.float32) + glow * (np.array(VIOLET, np.float32) * 0.32)
    vign = (1 - 0.55 * (np.sqrt(((x - W / 2) / W) ** 2 + ((y - H / 2) / H) ** 2) * 1.4) ** 2)[..., None]
    return np.clip(base * vign, 0, 255).astype(np.uint8)


class _Particles:
    def __init__(self, seed: int, n: int = 70):
        r = np.random.default_rng(seed)
        self.p = r.uniform([0, 0], [W, H], (n, 2))
        self.v = r.uniform([-6, -22], [6, -6], (n, 2))
        self.s = r.uniform(1.5, 5, n)
        self.a = r.uniform(40, 140, n)

    def draw(self, d: ImageDraw.ImageDraw, t: float):
        pos = (self.p + self.v * t * 3) % [W, H]
        for (x, y), s, a in zip(pos, self.s, self.a):
            d.ellipse([x - s, y - s, x + s, y + s], fill=(*CREAM, int(a)))


def _text_center(d: ImageDraw.ImageDraw, xy, text, font, fill, scale: float = 1.0, base: Image.Image | None = None):
    """Draw text centred at xy; scale != 1 renders on a layer and resizes (for pops)."""
    if abs(scale - 1) < 0.01 or base is None:
        d.text(xy, text, font=font, fill=fill, anchor="mm")
        return
    bbox = d.textbbox((0, 0), text, font=font, anchor="lt")
    tw, th = bbox[2] - bbox[0] + 20, bbox[3] - bbox[1] + 20
    layer = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((10, 10), text, font=font, fill=fill, anchor="lt")
    nw, nh = max(1, int(tw * scale)), max(1, int(th * scale))
    layer = layer.resize((nw, nh), Image.LANCZOS)
    base.alpha_composite(layer, (int(xy[0] - nw / 2), int(xy[1] - nh / 2)))


def _wrap(text: str, font, max_w: int, d: ImageDraw.ImageDraw) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if d.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


# ---------------------------------------------------------------- frame painters
def _kinetic(img, d, t, dur, g):
    text = (g.get("text") or "").upper()
    font = _font("ariblk.ttf", 104)
    lines = _wrap(text, font, W - 160, d)[:5]
    words_total = sum(len(l.split()) for l in lines) or 1
    per = min(0.42, (dur * 0.6) / words_total)
    y0 = H / 2 - (len(lines) - 1) * 70
    k = 0
    accent_idx = max(range(words_total), key=lambda i: len(text.split()[i]) if i < len(text.split()) else 0)
    for li, line in enumerate(lines):
        ws = line.split()
        widths = [d.textlength(w + " ", font=font) for w in ws]
        x = W / 2 - sum(widths) / 2
        for w, wd in zip(ws, widths):
            appear = k * per
            if t >= appear:
                pop = _back((t - appear) / 0.28)
                col = TEAL if k == accent_idx else CREAM
                _text_center(d, (x + wd / 2 - 14, y0 + li * 140), w, font, (*col, 255), scale=max(0.05, pop), base=img)
            x += wd
            k += 1


def _stat(img, d, t, dur, g):
    value, label = str(g.get("value", "")), (g.get("label") or "").upper()
    m = re.fullmatch(r"(\d{1,6})(%?)", value.replace(",", ""))
    shown = value
    if m and not (len(m.group(1)) == 4 and m.group(1).startswith(("18", "19", "20"))):  # count up, but not years
        n = int(m.group(1))
        shown = f"{int(n * _ease(t / (dur * 0.55))):,}{m.group(2)}"
    pop = _back(t / 0.45)
    ring = _ease(t / (dur * 0.6))
    cx, cy, r = W / 2, H / 2 - 80, 330
    d.arc([cx - r, cy - r, cx + r, cy + r], -90, -90 + 360 * ring, fill=(*VIOLET, 255), width=10)
    d.arc([cx - r - 26, cy - r - 26, cx + r + 26, cy + r + 26], 90, 90 + 200 * ring, fill=(*TEAL, 160), width=4)
    _text_center(d, (cx, cy), shown, _font("ariblk.ttf", 210 if len(shown) <= 5 else 150), (*CREAM, 255), scale=max(0.05, pop), base=img)
    if label:
        a = int(255 * _ease((t - 0.35) / 0.4))
        f = _font("arialbd.ttf", 56)
        for i, line in enumerate(_wrap(label, f, W - 200, d)[:3]):
            d.text((cx, cy + r + 110 + i * 72 + (1 - _ease((t - 0.35) / 0.4)) * 40), line, font=f, fill=(*CREAM, a), anchor="mm")


def _split(img, d, t, dur, g):
    left, right = (g.get("left") or "A").upper(), (g.get("right") or "B").upper()
    s = _ease(t / 0.6)
    pw = W // 2 - 30
    for i, (lab, col) in enumerate(((left, VIOLET), (right, TEAL))):
        x0 = (30 - (1 - s) * W / 2) if i == 0 else (W // 2 + (1 - s) * W / 2)
        d.rounded_rectangle([x0, 420, x0 + pw - 10, 1500], 36, fill=(*PANEL, 235), outline=(*col, 255), width=5)
        f = _font("ariblk.ttf", 84 if len(lab) <= 7 else 62)
        for j, line in enumerate(_wrap(lab, f, pw - 70, d)[:3]):
            d.text((x0 + (pw - 10) / 2, 1180 + j * 92), line, font=f, fill=(*CREAM, 255), anchor="mm")
        d.ellipse([x0 + pw / 2 - 95, 560, x0 + pw / 2 + 75, 730], outline=(*col, 200), width=6)
    vs = _back((t - 0.5) / 0.35)
    if t > 0.5:
        r = 78 * max(0.05, vs)
        d.ellipse([W / 2 - r, 900 - r, W / 2 + r, 900 + r], fill=(*BG, 255), outline=(*CREAM, 255), width=5)
        _text_center(d, (W / 2, 900), "VS", _font("ariblk.ttf", 64), (*CREAM, 255), scale=max(0.05, vs), base=img)
    if g.get("caption"):
        a = int(255 * _ease((t - 0.8) / 0.4))
        d.text((W / 2, 1640), g["caption"].upper(), font=_font("arialbd.ttf", 54), fill=(*CREAM, a), anchor="mm")


def _globe(img, d, t, dur, g):
    rng = np.random.default_rng(7)
    shape = g.get("shape", "sphere")
    n = 900
    if shape == "torus":
        u, v = rng.uniform(0, 2 * np.pi, n), rng.uniform(0, 2 * np.pi, n)
        pts = np.stack([(1 + 0.42 * np.cos(v)) * np.cos(u), (1 + 0.42 * np.cos(v)) * np.sin(u), 0.42 * np.sin(v)], 1) * 0.75
    else:
        k = np.arange(n) + 0.5
        phi, th = np.arccos(1 - 2 * k / n), np.pi * (1 + 5 ** 0.5) * k
        pts = np.stack([np.cos(th) * np.sin(phi), np.sin(th) * np.sin(phi), np.cos(phi)], 1)
    a, b = t * 0.9, 0.45 + 0.15 * math.sin(t)
    ry = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    rx = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
    p = pts @ ry.T @ rx.T
    grow = _ease(t / 0.9)
    scale, cx, cy = 380 * grow, W / 2, H / 2 - 60
    z = p[:, 2] + 3.2
    sx, sy = cx + p[:, 0] * scale * 3.2 / z, cy + p[:, 1] * scale * 3.2 / z
    order = np.argsort(-z)
    for i in order:
        depth = (3.2 + 1.2 - z[i]) / 2.4
        col = tuple(int(VIOLET[c] * (1 - depth) + TEAL[c] * depth) for c in range(3))
        r = 2 + 4 * depth
        d.ellipse([sx[i] - r, sy[i] - r, sx[i] + r, sy[i] + r], fill=(*col, int(90 + 165 * depth)))
    if g.get("label"):
        a = int(255 * _ease((t - 0.5) / 0.5))
        f = _font("arialbd.ttf", 60)
        for i, line in enumerate(_wrap(g["label"].upper(), f, W - 200, d)[:3]):
            d.text((W / 2, H / 2 + 520 + i * 76), line, font=f, fill=(*CREAM, a), anchor="mm")


def _title(img, d, t, dur, g):
    text = (g.get("text") or "").upper()
    f = _font("ariblk.ttf", 96)
    lines = _wrap(text, f, W - 180, d)[:4]
    y0 = H / 2 - (len(lines) - 1) * 62
    for i, line in enumerate(lines):
        reveal = _ease((t - i * 0.18) / 0.7)
        y = y0 + i * 124 + (1 - reveal) * 60
        d.text((W / 2, y), line, font=f, fill=(*CREAM, int(255 * reveal)), anchor="mm")
    sweep = _ease(t / (dur * 0.8))
    lx = 140 + (W - 280) * sweep
    d.line([140, y0 + len(lines) * 124 - 20, lx, y0 + len(lines) * 124 - 20], fill=(*TEAL, 255), width=6)


PAINTERS = {"kinetic_text": _kinetic, "stat": _stat, "split": _split, "globe3d": _globe, "title": _title}


def render_graphic(graphic: dict, duration: float, fps: int, out: Path, seed: int = 1) -> Path:
    """Render one motion-graphic shot to an H.264 mp4 (no audio)."""
    painter = PAINTERS.get(graphic.get("type"), _kinetic)
    frames = max(2, int(round(duration * fps)))
    bg = Image.fromarray(_background(seed % 4)).convert("RGBA")
    parts = _Particles(seed)
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
           "-pix_fmt", "yuv420p", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for f in range(frames):
            t = f / fps
            img = bg.copy()
            layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            d = ImageDraw.Draw(layer)
            parts.draw(d, t)
            painter(layer, d, t, duration, graphic)
            glow = layer.resize((W // 4, H // 4), Image.BILINEAR).filter(ImageFilter.GaussianBlur(4)).resize((W, H), Image.BILINEAR)
            img.alpha_composite(glow)
            img.alpha_composite(layer)
            proc.stdin.write(img.convert("RGB").tobytes())
        proc.stdin.close()
        err = proc.stderr.read().decode(errors="replace")
        if proc.wait() != 0:
            raise RuntimeError(f"motion graphic encode failed: {err[-800:]}")
    finally:
        if proc.poll() is None:
            proc.kill()
    return out
