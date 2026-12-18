"""Text-to-image providers. All return PNG/JPEG bytes. Swap freely via Settings > Media providers.

local      : procedural cinematic background generated on your machine (free, original, PLACEHOLDER quality)
cloudflare : FLUX.1 schnell on Cloudflare Workers AI (CLOUDFLARE_API_TOKEN + CLOUDFLARE_ACCOUNT_ID); free daily
             allowance, square output cropped to 9:16
openai     : gpt-image-1 (OPENAI_API_KEY)
replicate  : FLUX schnell (REPLICATE_API_TOKEN)
fal        : FLUX schnell (FAL_KEY)
"""
from __future__ import annotations

import base64
import hashlib
import io

import httpx
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

PALETTES = {
    "dark atmospheric mysteries": [(7, 7, 11), (27, 27, 47), (0, 224, 198)],
    "surreal dreamlike environments": [(18, 10, 40), (124, 92, 255), (255, 180, 220)],
    "hyper-detailed macro cinematography": [(5, 12, 10), (20, 90, 70), (230, 200, 120)],
    "immersive science visualisations": [(3, 5, 20), (20, 60, 160), (0, 224, 198)],
    "futuristic environments": [(5, 5, 15), (60, 20, 120), (0, 200, 255)],
    "smooth motion graphics": [(10, 10, 18), (124, 92, 255), (0, 224, 198)],
    "psychological visual metaphors": [(10, 8, 14), (90, 30, 60), (245, 241, 232)],
    "premium 3D animation": [(12, 10, 30), (90, 60, 200), (255, 140, 90)],
    "stylised documentary sequences": [(14, 12, 10), (80, 60, 40), (240, 220, 180)],
    "ultra-realistic cinematic storytelling": [(8, 10, 14), (40, 60, 80), (255, 170, 90)],
}

# Series art styles (modules/series/catalog.ART_STYLES "local"): colours for the free backgrounds in each look
SERIES_PALETTES = {
    "epic": [(18, 12, 6), (122, 84, 34), (233, 194, 122)],
    "playful": [(20, 40, 110), (255, 79, 163), (255, 216, 74)],
    "warm": [(30, 16, 8), (138, 75, 29), (231, 183, 122)],
    "dark": [(8, 10, 7), (61, 74, 44), (163, 160, 122)],
    "cinematic": [(11, 14, 19), (60, 77, 95), (255, 174, 92)],
    "wonder": [(27, 15, 61), (124, 92, 255), (255, 180, 220)],
    "retro": [(26, 26, 26), (194, 59, 34), (243, 227, 181)],
    "soft": [(23, 58, 44), (105, 179, 140), (255, 233, 176)],
    "fantasy": [(5, 10, 24), (18, 59, 90), (95, 208, 214)],
}


def _palette(style: str):
    if style in PALETTES:
        return PALETTES[style]
    from ..modules.series.catalog import ART_STYLES  # a series passes its art style's prompt as the style

    for a in ART_STYLES.values():
        if style and style.startswith(a["prompt"][:40]):
            return SERIES_PALETTES.get(a["local"], PALETTES["dark atmospheric mysteries"])
    return PALETTES["dark atmospheric mysteries"]


class ImageProviderError(Exception):
    pass


def local_image(prompt: str, style: str, width: int = 1080, height: int = 1920) -> bytes:
    """Deterministic, original procedural art: light source, haze, orbs, grain. Clearly a placeholder."""
    seed = int(hashlib.sha256(prompt.encode()).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)
    base, mid, accent = _palette(style)
    y = np.linspace(0, 1, height)[:, None]
    x = np.linspace(0, 1, width)[None, :]
    img = np.zeros((height, width, 3), dtype=np.float32)
    for c in range(3):
        img[..., c] = base[c] + (mid[c] - base[c]) * (y ** 1.6)
    # motivated light source
    lx, ly = rng.uniform(0.25, 0.75), rng.uniform(0.15, 0.45)
    d = np.sqrt(((x - lx) * width / height) ** 2 + (y - ly) ** 2)
    glow = np.exp(-(d ** 2) / rng.uniform(0.02, 0.06))
    for c in range(3):
        img[..., c] += glow * accent[c] * 0.85
    # light rays
    ang = np.arctan2(y - ly, (x - lx) * width / height)
    rays = (np.sin(ang * rng.integers(9, 18) + rng.uniform(0, 6)) * 0.5 + 0.5) ** 6 * np.exp(-d * 2.2)
    for c in range(3):
        img[..., c] += rays * accent[c] * 0.25
    pil = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
    # floating orbs / particles (bokeh)
    over = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    dr = ImageDraw.Draw(over)
    for _ in range(int(rng.integers(25, 60))):
        r = int(rng.uniform(4, 40))
        cx, cy = int(rng.uniform(0, width)), int(rng.uniform(0, height))
        a = int(rng.uniform(20, 90))
        dr.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*accent, a))
    # a central symbolic shape (horizon / monolith / ring) so frames don't look empty
    shape = seed % 3
    if shape == 0:
        dr.rectangle([width * 0.44, height * 0.42, width * 0.56, height * 0.8], fill=(*base, 235))
    elif shape == 1:
        cx, cy, R = width / 2, height * 0.45, width * 0.28
        dr.ellipse([cx - R, cy - R, cx + R, cy + R], outline=(*accent, 200), width=6)
    else:
        dr.polygon([(0, height * 0.78), (width * 0.35, height * 0.62), (width * 0.6, height * 0.7),
                    (width, height * 0.6), (width, height), (0, height)], fill=(*base, 245))
    over = over.filter(ImageFilter.GaussianBlur(3))
    pil = Image.alpha_composite(pil.convert("RGBA"), over).convert("RGB")
    # haze + grain + vignette
    arr = np.asarray(pil).astype(np.float32)
    arr += rng.normal(0, 7, arr.shape)
    vig = 1 - 0.55 * (((x - 0.5) * 1.3) ** 2 + ((y - 0.5) * 1.1) ** 2) ** 0.9
    arr *= vig[..., None]
    out = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    buf = io.BytesIO()
    out.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def openai_image(prompt: str, key: str) -> bytes:
    r = httpx.post("https://api.openai.com/v1/images/generations", timeout=180,
                   headers={"Authorization": f"Bearer {key}"},
                   json={"model": "gpt-image-1", "prompt": prompt, "size": "1024x1536", "quality": "medium", "n": 1})
    if r.status_code != 200:
        raise ImageProviderError(f"OpenAI images {r.status_code}: {r.text[:300]}")
    return base64.b64decode(r.json()["data"][0]["b64_json"])


def replicate_image(prompt: str, key: str, model: str = "black-forest-labs/flux-schnell") -> bytes:
    r = httpx.post(f"https://api.replicate.com/v1/models/{model}/predictions", timeout=180,
                   headers={"Authorization": f"Bearer {key}", "Prefer": "wait"},
                   json={"input": {"prompt": prompt, "aspect_ratio": "9:16", "output_format": "png"}})
    if r.status_code >= 300:
        raise ImageProviderError(f"Replicate {r.status_code}: {r.text[:300]}")
    out = r.json().get("output")
    url = out[0] if isinstance(out, list) else out
    if not url:
        raise ImageProviderError(f"Replicate returned no output (status {r.json().get('status')})")
    return httpx.get(url, timeout=120).content


def fal_image(prompt: str, key: str) -> bytes:
    r = httpx.post("https://fal.run/fal-ai/flux/schnell", timeout=180, headers={"Authorization": f"Key {key}"},
                   json={"prompt": prompt, "image_size": "portrait_16_9", "num_images": 1})
    if r.status_code >= 300:
        raise ImageProviderError(f"fal {r.status_code}: {r.text[:300]}")
    return httpx.get(r.json()["images"][0]["url"], timeout=120).content


CF_MODEL = "@cf/black-forest-labs/flux-1-schnell"


def to_portrait(data: bytes, width: int = 1080, height: int = 1920) -> bytes:
    """Centre-crop any image to 9:16 and resize to the video frame (PNG)."""
    im = Image.open(io.BytesIO(data)).convert("RGB")
    w, h = im.size
    if w / h > width / height:
        cw = int(round(h * width / height))
        im = im.crop(((w - cw) // 2, 0, (w - cw) // 2 + cw, h))
    else:
        ch = int(round(w * height / width))
        im = im.crop((0, (h - ch) // 2, w, (h - ch) // 2 + ch))
    buf = io.BytesIO()
    im.resize((width, height), Image.LANCZOS).save(buf, "PNG")
    return buf.getvalue()


def cloudflare_raw(prompt: str, key: str, account_id: str | None, steps: int = 6) -> bytes:
    """One square FLUX.1 schnell image (JPEG bytes) from Cloudflare Workers AI."""
    if not account_id:
        raise ImageProviderError("Cloudflare account ID is not set (Admin → Integrations)")
    r = httpx.post(f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{CF_MODEL}", timeout=120,
                   headers={"Authorization": f"Bearer {key}"}, json={"prompt": prompt[:2048], "steps": min(8, steps)})
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200 or not (body.get("result") or {}).get("image"):
        errs = "; ".join(str(e.get("message", e)) for e in body.get("errors", [])) or r.text[:300]
        raise ImageProviderError(f"Cloudflare Workers AI {r.status_code}: {errs}")
    return base64.b64decode(body["result"]["image"])


def cloudflare_image(prompt: str, key: str, account_id: str | None = None) -> bytes:
    # The model makes square images, so ask for the subject in the middle: the sides are cropped to 9:16.
    return to_portrait(cloudflare_raw(f"{prompt}. Main subject centred in the middle third of the frame.", key,
                                      account_id))


PROVIDERS = {
    "cloudflare": ("CLOUDFLARE_API_TOKEN", cloudflare_image, "cloudflare:flux-schnell"),
    "openai": ("OPENAI_API_KEY", openai_image, "openai:gpt-image-1"),
    "replicate": ("REPLICATE_API_TOKEN", replicate_image, "replicate:flux-schnell"),
    "fal": ("FAL_KEY", fal_image, "fal:flux-schnell"),
}
AUTO_ORDER = ["cloudflare", "fal", "replicate", "openai"]  # cheapest first (Cloudflare: free daily allowance)
# Settings a provider needs besides its key, passed to it as extra arguments
EXTRA_SETTINGS = {"cloudflare": ["CLOUDFLARE_ACCOUNT_ID"]}
# Providers whose failure (e.g. the free daily allowance is used up) falls back to the free local background
FALLBACK_TO_LOCAL = {"cloudflare"}
