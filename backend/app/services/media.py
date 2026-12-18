"""Asset generation with provider selection, caching (reusable assets), cost guard and licensing records."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
import uuid
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Asset
from ..providers import images as img_p
from ..providers import video as vid_p
from ..providers import voice as voice_p
from ..security import get_secret
from . import costs
from .app_settings import get_setting


class MediaError(Exception):
    pass


@lru_cache
def ffmpeg_exe() -> str:
    s = get_settings()
    if s.ffmpeg_path:
        return s.ffmpeg_path
    sys_ff = shutil.which("ffmpeg")
    if sys_ff:
        return sys_ff
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def run_ffmpeg(args: list[str], cwd: Path | None = None, timeout: int = 1800) -> str:
    p = subprocess.run([ffmpeg_exe(), "-hide_banner", "-y", *args], cwd=str(cwd) if cwd else None,
                       capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise MediaError(f"ffmpeg failed ({p.returncode}): {p.stderr[-2500:]}")
    return p.stderr


def media_root() -> Path:
    return get_settings().media_dir


def _store(data: bytes, sub: str, ext: str) -> Path:
    d = media_root() / sub
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{uuid.uuid4().hex}.{ext}"
    p.write_bytes(data)
    return p


def rel(p: Path | str) -> str:
    return Path(p).resolve().relative_to(media_root().resolve()).as_posix()


def abs_path(relpath: str) -> Path:
    return media_root() / relpath


def _hash(*parts: str) -> str:
    return hashlib.sha256("||".join(parts).encode()).hexdigest()


def resolve_provider(db: Session, kind: str) -> str:
    """'auto' picks the cheapest configured provider, falling back to the free local one."""
    pref = get_setting(db, "media_providers").get(kind, "auto")
    registry = {"image": img_p.PROVIDERS, "voice": voice_p.PROVIDERS, "video": vid_p.PROVIDERS}[kind]
    order = {"image": img_p.AUTO_ORDER, "voice": voice_p.AUTO_ORDER, "video": vid_p.AUTO_ORDER}[kind]
    if pref in ("local", "kenburns"):
        return "local"
    allowed = [n for n in order if _provider_allowed(db, kind, n)]
    extra = img_p.EXTRA_SETTINGS if kind == "image" else {}

    def ready(name: str) -> bool:
        return bool(get_secret(db, registry[name][0])) and all(get_secret(db, k) for k in extra.get(name, []))

    if pref == "auto" or pref not in allowed:
        for name in allowed:
            if ready(name):
                return name
        return "local"
    if ready(pref):
        return pref
    return "local"


def availability(db: Session) -> dict:
    """Which paid AI features actually work right now, for public pages. Booleans only, never key values."""
    from . import llm

    def has(reg: dict) -> set[str]:
        return {n for n, entry in reg.items() if get_secret(db, entry[0])}
    image, video, voice = has(img_p.PROVIDERS), has(vid_p.PROVIDERS), has(voice_p.PROVIDERS)
    providers = sorted(image | video | voice | ({"claude"} if llm.available(db) else set()))
    return {"ai_writing": llm.available(db), "ai_video": bool(video), "ai_images": bool(image),
            "ai_voice": bool(voice), "premium_voice": "elevenlabs" in voice,
            "premium_video": bool(video & {"runway", "fal"}), "providers": providers}


def _premium_ok(db: Session) -> bool:
    from .. import tenancy

    ws = tenancy.current(db)
    if ws is None:
        return True
    from . import billing

    return billing.effective_plan(db, ws).premium_models


def _provider_allowed(db: Session, kind: str, name: str) -> bool:
    """Providers whose every model is premium are skipped for plans without premium models."""
    from .plans import PREMIUM_PRICE_KEYS

    if kind == "video":
        _, i2v, t2v, ipk, tpk = vid_p.PROVIDERS[name]
        keys = [k for k in (ipk if i2v else None, tpk if t2v else None) if k]
    else:
        keys = [{"image": img_p.PROVIDERS, "voice": voice_p.PROVIDERS}[kind][name][2]]
    return _premium_ok(db) or any(k not in PREMIUM_PRICE_KEYS for k in keys)


def _price(pk: str | None) -> tuple[float | None, str | None]:
    if not pk:
        return None, None
    m = costs.MEDIA_PRICES.get(pk, {})
    return m.get("usd"), m.get("note")


def provider_matrix(db: Session) -> dict:
    notes = {"image": "procedural placeholder art", "video": "image motion + motion graphics (FFmpeg)",
             "voice": "Piper neural voice (Joe, CC0) for male styles; Windows SAPI for others"}
    out = {}
    for kind, reg in (("image", img_p.PROVIDERS), ("video", vid_p.PROVIDERS), ("voice", voice_p.PROVIDERS)):
        opts = [{"name": "local", "configured": True, "price": 0.0, "unit": "free", "note": notes[kind]}]
        for n, entry in reg.items():
            if kind == "video":
                key, i2v, t2v, ipk, tpk = entry
                price, note = _price(ipk or tpk)
                modes = [m for m, f in (("image-to-video", i2v), ("text-to-video", t2v)) if f]
                opts.append({"name": n, "configured": bool(get_secret(db, key)), "price": price, "unit": "second",
                             "note": note, "modes": modes, "t2v_price": _price(tpk)[0]})
            else:
                key, _, pk = entry
                price, note = _price(pk)
                opts.append({"name": n, "configured": bool(get_secret(db, key)), "price": price,
                             "unit": costs.MEDIA_PRICES.get(pk, {}).get("unit"), "note": note})
        out[kind] = {"selected": resolve_provider(db, kind),
                     "preference": get_setting(db, "media_providers").get(kind, "auto"), "options": opts}
    return out


# ---------------------------------------------------------------- images
def scene_image(db: Session, *, prompt: str, style: str, script_id: int | None, scene_index: int | None,
                video_id: int | None = None, confirmed: bool = True, force_provider: str | None = None) -> Asset:
    provider = force_provider or resolve_provider(db, "image")
    # free backgrounds take their colours from the style, so the style is part of their cache key
    h = _hash("image", provider, prompt) if provider != "local" else _hash("image", "local", prompt, style or "")
    cached = db.query(Asset).filter_by(prompt_hash=h, kind="image").first()
    if cached and abs_path(cached.path).exists():
        return cached
    if provider in img_p.FALLBACK_TO_LOCAL:
        try:
            return _provider_image(db, provider, h, prompt=prompt, style=style, script_id=script_id,
                                   scene_index=scene_index, video_id=video_id, confirmed=confirmed)
        except MediaError:
            # e.g. the free daily allowance is used up: this scene gets the free local background instead,
            # cached under the local key so tomorrow's renders try the provider again
            provider = "local"
            h = _hash("image", "local", prompt, style or "")
            cached = db.query(Asset).filter_by(prompt_hash=h, kind="image").first()
            if cached and abs_path(cached.path).exists():
                return cached
    if provider == "local":
        data = img_p.local_image(prompt, style)
        p = _store(data, "images", "png")
        a = Asset(kind="image", provider="local", prompt=prompt, prompt_hash=h, path=rel(p),
                  license="original (generated locally)", is_placeholder=True, script_id=script_id,
                  scene_index=scene_index, meta={"style": style})
    else:
        return _provider_image(db, provider, h, prompt=prompt, style=style, script_id=script_id,
                               scene_index=scene_index, video_id=video_id, confirmed=confirmed)
    db.add(a)
    db.commit()
    return a


def _provider_image(db: Session, provider: str, h: str, *, prompt: str, style: str, script_id, scene_index,
                    video_id, confirmed: bool) -> Asset:
    key_name, fn, price_key = img_p.PROVIDERS[provider]
    est = costs.estimate_media(price_key, 1)
    costs.guard(db, est, f"image via {provider}", confirmed=confirmed, video_id=video_id, price_key=price_key)
    extra = [get_secret(db, k) for k in img_p.EXTRA_SETTINGS.get(provider, [])]
    try:
        data = fn(prompt, get_secret(db, key_name), *extra)
    except Exception as e:
        costs.record(db, provider=provider, operation="image", cost_usd=0, unit_type="image", success=False,
                     error=str(e)[:500], script_id=script_id, video_id=video_id)
        raise MediaError(str(e)) from e
    costs.record(db, provider=provider, model=price_key, operation="image", cost_usd=est, output_units=1,
                 unit_type="image", script_id=script_id, video_id=video_id)
    p = _store(data, "images", "png")
    a = Asset(kind="image", provider=provider, prompt=prompt, prompt_hash=h, path=rel(p), cost_usd=est,
              license=f"{provider} generated (see provider terms)",
              license_notes="Commercial use permitted under provider terms at time of writing; verify for your plan.",
              script_id=script_id, scene_index=scene_index, meta={"style": style})
    db.add(a)
    db.commit()
    return a


def plan_clip(db: Session, method: str, has_real_keyframe: bool, duration: float) -> dict:
    """Decide how an AI-video shot will actually be produced, and what it will cost (no side effects)."""
    provider = resolve_provider(db, "video")
    if provider == "local" or method not in ("t2v", "i2v"):
        return {"provider": "local", "mode": None, "usd": 0.0, "seconds": 0}
    _, i2v, t2v, ipk, tpk = vid_p.PROVIDERS[provider]
    if not _premium_ok(db):  # standard plans: only non-premium modes of this provider
        from .plans import PREMIUM_PRICE_KEYS

        i2v = i2v if ipk not in PREMIUM_PRICE_KEYS else None
        t2v = t2v if tpk not in PREMIUM_PRICE_KEYS else None
    mode = method
    if mode == "i2v" and (not i2v or not has_real_keyframe):
        mode = "t2v" if t2v else None  # i2v from placeholder art would waste money
    if mode == "t2v" and not t2v:
        mode = "i2v" if (i2v and has_real_keyframe) else None
    if not mode:
        return {"provider": "local", "mode": None, "usd": 0.0, "seconds": 0,
                "note": f"{provider} needs a real keyframe image for this shot (add an image provider)"
                + ("" if _premium_ok(db) else ", or upgrade for premium text-to-video")}
    secs = vid_p.billed_seconds(provider, duration)
    return {"provider": provider, "mode": mode, "seconds": secs,
            "usd": round(costs.estimate_media(ipk if mode == "i2v" else tpk, secs), 4)}


def shot_clip(db: Session, *, method: str, prompt: str, image: Asset | None, duration: float,
              script_id: int | None, scene_index: int | None, video_id: int | None,
              confirmed: bool = True) -> tuple[Asset | None, str]:
    """Generate (or reuse) an AI video clip for one storyboard shot. Returns (asset or None, note)."""
    has_kf = bool(image and not image.is_placeholder)
    plan = plan_clip(db, method, has_kf, duration)
    if plan["provider"] == "local":
        return None, plan.get("note", "no AI video provider configured")
    provider, mode, secs = plan["provider"], plan["mode"], plan["seconds"]
    h = _hash("clip", provider, mode, image.path if (mode == "i2v" and image) else "", prompt, str(secs))
    cached = db.query(Asset).filter_by(prompt_hash=h, kind="video").first()
    if cached and abs_path(cached.path).exists():
        return cached, f"{provider} {mode} (cached, $0)"
    key_name, i2v, t2v, ipk, tpk = vid_p.PROVIDERS[provider]
    est = plan["usd"]
    from .credits import InsufficientCredits

    try:
        costs.guard(db, est, f"{mode} clip via {provider} ({secs}s)", confirmed=confirmed, video_id=video_id,
                    price_key=ipk if mode == "i2v" else tpk, ai_video_seconds=secs)
    except (costs.PlanLimit, InsufficientCredits) as e:
        return None, f"AI video skipped, free shot used instead: {e}"
    try:
        if mode == "i2v":
            data = i2v(abs_path(image.path).read_bytes(), prompt, get_secret(db, key_name), duration)
        else:
            data = t2v(prompt, get_secret(db, key_name), duration)
    except Exception as e:
        # Runway/fal charge for moderation rejections; record what we know (cost unknown -> 0) and fall back.
        costs.record(db, provider=provider, model=ipk if mode == "i2v" else tpk, operation=mode, cost_usd=0,
                     unit_type="second", success=False, error=str(e)[:500], script_id=script_id, video_id=video_id)
        return None, f"{provider} {mode} failed: {str(e)[:160]}"
    costs.record(db, provider=provider, model=ipk if mode == "i2v" else tpk, operation=mode, cost_usd=est,
                 output_units=secs, unit_type="second", script_id=script_id, video_id=video_id)
    p = _store(data, "clips", "mp4")
    a = Asset(kind="video", provider=provider, prompt=prompt, prompt_hash=h, path=rel(p), cost_usd=est,
              license=f"{provider} generated (see provider terms)",
              license_notes="AI-generated footage: label it as AI-generated content when publishing.",
              script_id=script_id, scene_index=scene_index, meta={"mode": mode, "seconds": secs})
    db.add(a)
    db.commit()
    return a, f"{provider} {mode} {secs}s ${est:.2f}"


# ---------------------------------------------------------------- voice
def to_wav48k(src: Path) -> Path:
    out = src.with_suffix(".48k.wav")
    if not out.exists():
        run_ffmpeg(["-i", str(src), "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", str(out)])
    return out


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        n = w.getnframes()
        raw = w.readframes(n)
        ch = w.getnchannels()
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x


def trim_silence(x: np.ndarray, sr: int = 48000, thr: float = 0.012) -> np.ndarray:
    idx = np.where(np.abs(x) > thr)[0]
    if len(idx) == 0:
        return x
    a = max(0, idx[0] - int(0.03 * sr))
    b = min(len(x), idx[-1] + int(0.12 * sr))
    return x[a:b]


def voice_line(db: Session, *, text: str, style: str, script_id: int | None, scene_index: int | None,
               video_id: int | None = None, confirmed: bool = True) -> Asset:
    provider = resolve_provider(db, "voice")
    h = _hash("voice", provider if provider != "local" else f"local:{voice_p.piper_voice_for(style) or 'sapi'}", style, text)
    cached = db.query(Asset).filter_by(prompt_hash=h, kind="voice").first()
    if cached and abs_path(cached.path).exists():
        return cached
    cost = 0.0
    if provider == "local":
        piper_name = voice_p.piper_voice_for(style)
        if piper_name:
            data, ext, words, lic = voice_p.piper_tts(text, style)
            provider = f"piper:{piper_name}"
        else:
            data, ext, words = voice_p.local_tts(text, style)
            lic = "Windows SAPI system voice (personal use; review Microsoft terms before commercial use)"
    else:
        key_name, fn, price_key = voice_p.PROVIDERS[provider]
        cost = costs.estimate_media(price_key, max(1, len(text)) / 1000)
        costs.guard(db, cost, f"voiceover via {provider}", confirmed=confirmed, video_id=video_id, price_key=price_key)
        try:
            data, ext, words = fn(text, style, get_secret(db, key_name))
        except Exception as e:
            costs.record(db, provider=provider, operation="tts", cost_usd=0, unit_type="chars", success=False,
                         error=str(e)[:500], script_id=script_id, video_id=video_id)
            raise MediaError(str(e)) from e
        costs.record(db, provider=provider, model=price_key, operation="tts", cost_usd=cost, input_units=len(text),
                     unit_type="chars", script_id=script_id, video_id=video_id)
        lic = f"{provider} stock voice (see provider terms; AI voice disclosure recommended)"
    p = _store(data, "voice", ext)
    a = Asset(kind="voice", provider=provider, prompt=text, prompt_hash=h, path=rel(p), license=lic, cost_usd=cost,
              script_id=script_id, scene_index=scene_index,
              meta={"style": style, "word_timings": words, "timing_source": "provider" if words else "estimated"})
    db.add(a)
    db.commit()
    return a
