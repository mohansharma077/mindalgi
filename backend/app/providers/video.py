"""AI video providers: text-to-video (t2v) and image-to-video (i2v), vertical 9:16.

runway    : Runway developer API (RUNWAYML_API_SECRET)
            i2v  POST /v1/image_to_video  model gen4_turbo (5 credits/s = $0.05/s), ratio 720:1280, duration 2-10
            t2v  POST /v1/text_to_video   model gen4.5     (12 credits/s = $0.12/s), ratio 720:1280, duration 2-10
            poll GET /v1/tasks/{id} (>= 5 s apart); output URLs expire in 24-48 h, so we download immediately.
fal       : Kling v3 Pro on fal's queue API (FAL_KEY), $0.14/s both modes
            t2v fal-ai/kling-video/v3/pro/text-to-video   (prompt, duration "3".."15", aspect_ratio "9:16")
            i2v fal-ai/kling-video/v3/pro/image-to-video  (start_image_url; output ratio follows the image)
replicate : Kling image-to-video on Replicate (REPLICATE_API_TOKEN), price is an estimate

Request shapes follow each provider's published docs (checked Dec 2026). They have NOT been exercised
with your credentials yet: the first real run is the verification. Every failure raises
VideoProviderError; the renderer then falls back to the free image-motion shot, so one failed clip
never kills a render. Moderation rejections are marked non-retryable (retrying costs money again).
"""
from __future__ import annotations

import base64
import io
import math
import time

import httpx

RUNWAY_BASE = "https://api.dev.runwayml.com"
RUNWAY_VERSION = "2024-11-06"
NEGATIVE = "blurry, distorted, low quality, watermark, text, logo, subtitles, deformed hands, extra limbs"


class VideoProviderError(Exception):
    def __init__(self, message: str, retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable


def _jpeg_data_uri(image: bytes, max_bytes: int = 3_000_000) -> str:
    """Re-encode as JPEG so the data URI stays under Runway's 5 MB data-URI limit."""
    from PIL import Image

    im = Image.open(io.BytesIO(image)).convert("RGB")
    q = 92
    while True:
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q)
        if buf.tell() <= max_bytes or q <= 60:
            break
        q -= 8
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def _download(url: str) -> bytes:
    r = httpx.get(url, timeout=300, follow_redirects=True)
    if r.status_code >= 300 or len(r.content) < 1000:
        raise VideoProviderError(f"download failed ({r.status_code})")
    return r.content


# ---------------------------------------------------------------- Runway
def _runway_headers(key: str) -> dict:
    return {"Authorization": f"Bearer {key}", "X-Runway-Version": RUNWAY_VERSION, "Content-Type": "application/json"}


def _runway_run(path: str, body: dict, key: str, timeout_s: int = 900) -> bytes:
    h = _runway_headers(key)
    r = httpx.post(f"{RUNWAY_BASE}{path}", headers=h, json=body, timeout=60)
    if r.status_code == 429:
        raise VideoProviderError("Runway rate limit (429); try again shortly")
    if r.status_code >= 300:
        raise VideoProviderError(f"Runway {path} {r.status_code}: {r.text[:300]}", retryable=r.status_code >= 500)
    task_id = r.json()["id"]
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        time.sleep(6)  # docs: don't expect updates more often than every 5 s
        t = httpx.get(f"{RUNWAY_BASE}/v1/tasks/{task_id}", headers=h, timeout=30).json()
        st = t.get("status")
        if st == "SUCCEEDED":
            return _download(t["output"][0])
        if st in ("FAILED", "CANCELLED"):
            code = t.get("failureCode") or ""
            safety = "SAFETY" in code or code == "ASSET.INVALID"
            raise VideoProviderError(f"Runway task {st}: {code} {t.get('failure', '')}".strip(), retryable=not safety)
    raise VideoProviderError("Runway task timed out")


def _runway_duration(d: float) -> int:
    return int(min(10, max(2, math.ceil(d))))


def runway_i2v(image: bytes, prompt: str, key: str, duration: float = 5) -> bytes:
    return _runway_run("/v1/image_to_video", {
        "model": "gen4_turbo", "promptImage": _jpeg_data_uri(image), "promptText": prompt[:1000],
        "ratio": "720:1280", "duration": _runway_duration(duration)}, key)


def runway_t2v(prompt: str, key: str, duration: float = 5) -> bytes:
    return _runway_run("/v1/text_to_video", {
        "model": "gen4.5", "promptText": prompt[:1000], "ratio": "720:1280", "duration": _runway_duration(duration)}, key)


# ---------------------------------------------------------------- fal (Kling v3 Pro)
def _fal_run(endpoint: str, body: dict, key: str, timeout_s: int = 900) -> bytes:
    h = {"Authorization": f"Key {key}", "Content-Type": "application/json"}
    r = httpx.post(f"https://queue.fal.run/{endpoint}", headers=h, json=body, timeout=60)
    if r.status_code >= 300:
        raise VideoProviderError(f"fal submit {r.status_code}: {r.text[:300]}", retryable=r.status_code >= 500)
    j = r.json()
    status_url, response_url = j["status_url"], j["response_url"]  # use the returned URLs (owner/app form)
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        time.sleep(5)
        s = httpx.get(status_url, headers=h, timeout=30).json()
        if s.get("status") == "COMPLETED":
            if s.get("error"):
                raise VideoProviderError(f"fal failed: {s.get('error_type')} {s.get('error')}", retryable=False)
            out = httpx.get(response_url, headers=h, timeout=60).json()
            video = out.get("video") or (out.get("data") or {}).get("video")
            if not video:
                raise VideoProviderError(f"fal returned no video: {str(out)[:200]}")
            return _download(video["url"])
        if s.get("error"):
            raise VideoProviderError(f"fal failed: {s.get('error_type')} {s.get('error')}", retryable=False)
    raise VideoProviderError("fal job timed out")


def _fal_duration(d: float) -> str:
    return str(int(min(15, max(3, math.ceil(d)))))


def fal_i2v(image: bytes, prompt: str, key: str, duration: float = 5) -> bytes:
    return _fal_run("fal-ai/kling-video/v3/pro/image-to-video", {
        "start_image_url": _jpeg_data_uri(image), "prompt": prompt[:2000], "duration": _fal_duration(duration),
        "negative_prompt": NEGATIVE, "generate_audio": False}, key)


def fal_t2v(prompt: str, key: str, duration: float = 5) -> bytes:
    return _fal_run("fal-ai/kling-video/v3/pro/text-to-video", {
        "prompt": prompt[:2000], "duration": _fal_duration(duration), "aspect_ratio": "9:16",
        "negative_prompt": NEGATIVE, "generate_audio": False}, key)


# ---------------------------------------------------------------- Replicate
def replicate_i2v(image: bytes, prompt: str, key: str, duration: float = 5,
                  model: str = "kwaivgi/kling-v1.6-standard", timeout_s: int = 900) -> bytes:
    h = {"Authorization": f"Bearer {key}"}
    r = httpx.post(f"https://api.replicate.com/v1/models/{model}/predictions", headers=h, timeout=60, json={
        "input": {"prompt": prompt, "start_image": _jpeg_data_uri(image), "duration": 10 if duration > 5 else 5,
                  "aspect_ratio": "9:16", "negative_prompt": NEGATIVE}})
    if r.status_code >= 300:
        raise VideoProviderError(f"Replicate submit {r.status_code}: {r.text[:300]}", retryable=r.status_code >= 500)
    pred = r.json()
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if pred.get("status") == "succeeded":
            out = pred["output"]
            return _download(out[0] if isinstance(out, list) else out)
        if pred.get("status") in ("failed", "canceled"):
            raise VideoProviderError(f"Replicate failed: {pred.get('error')}", retryable=False)
        time.sleep(5)
        pred = httpx.get(pred["urls"]["get"], headers=h, timeout=30).json()
    raise VideoProviderError("Replicate job timed out")


def billed_seconds(provider: str, duration: float) -> int:
    """Seconds the provider will actually bill for a clip of the requested length."""
    if provider == "runway":
        return _runway_duration(duration)
    if provider == "fal":
        return int(_fal_duration(duration))
    return 10 if duration > 5 else 5


# name -> (credential, i2v fn | None, t2v fn | None, i2v price key, t2v price key)
PROVIDERS = {
    "runway": ("RUNWAYML_API_SECRET", runway_i2v, runway_t2v, "runway:gen4_turbo-i2v", "runway:gen4.5-t2v"),
    "fal": ("FAL_KEY", fal_i2v, fal_t2v, "fal:kling-v3-pro-i2v", "fal:kling-v3-pro-t2v"),
    "replicate": ("REPLICATE_API_TOKEN", replicate_i2v, None, "replicate:kling-i2v", None),
}
AUTO_ORDER = ["runway", "fal", "replicate"]  # cheapest per second first
