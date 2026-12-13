"""Voiceover providers. Each returns (audio_bytes, extension, word_timings|None).

piper      : Piper neural TTS, runs locally (free). Only voices whose model card licence allows
             publishing are registered (en_US "joe", CC0). Models live in backend/data/voices.
local      : Windows SAPI voices via pyttsx3 (offline, free; robotic; fallback when no Piper voice fits)
openai     : gpt-4o-mini-tts with tone instructions (OPENAI_API_KEY)
elevenlabs : premium voices + real character-level timestamps -> exact word captions (ELEVENLABS_API_KEY)

Only use voices you have rights to: provider stock voices under their terms, or your own
cloned voice. Never clone a real person without their consent.
"""
from __future__ import annotations

import base64
import os
import tempfile

import httpx

VOICE_STYLES = {
    # style id: (label, openai voice, openai instructions, elevenlabs voice id (stock), gender)
    "calm_narrator_m": ("Calm narrator (male)", "onyx", "Calm, intimate, cinematic documentary narrator. Measured pace, natural pauses, low warmth.", "pNInz6obpgDQGcFmaJgB", "male"),
    "calm_narrator_f": ("Calm narrator (female)", "shimmer", "Soft, intimate, curious storyteller. Gentle pace, lets key words land.", "EXAVITQu4vr4xnSDxMaL", "female"),
    "mystery_m": ("Mystery (male)", "ash", "Hushed, suspenseful, like telling a secret late at night. Slow build.", "VR6AewLTigWG4xSOukaG", "male"),
    "mystery_f": ("Mystery (female)", "sage", "Hushed, suspenseful, slightly breathy, slow build to reveals.", "XB0fDUnXU5powFXDhCwa", "female"),
    "energetic_f": ("Energetic explainer (female)", "coral", "Bright, energetic, quick but clear, playful emphasis.", "21m00Tcm4TlvDq8ikWAM", "female"),
    "energetic_m": ("Energetic explainer (male)", "echo", "Upbeat, punchy explainer with crisp emphasis.", "TxGEqnHWrfWFTfGW9XjX", "male"),
}


class VoiceProviderError(Exception):
    pass


# Piper voices we allow: licence checked against each voice's MODEL_CARD in rhasspy/piper-voices.
# (ryan / hfc_* are CC BY-NC-SA, alan is all-rights-reserved -> deliberately not listed.)
PIPER_VOICES = {
    "en_US-joe-medium": {"gender": "male", "label": "Joe (US male)",
                         "license": "Piper voice 'joe' - CC0 public-domain dedication (rhasspy/piper-voices MODEL_CARD)"},
}
PIPER_PACE = {"calm": 1.06, "mystery": 1.14, "energetic": 0.92}


def _voices_dir():
    from ..config import DATA_DIR

    return DATA_DIR / "voices"


def piper_voice_for(style: str) -> str | None:
    gender = VOICE_STYLES.get(style, VOICE_STYLES["calm_narrator_m"])[4]
    for name, meta in PIPER_VOICES.items():
        if meta["gender"] == gender and (_voices_dir() / f"{name}.onnx").exists():
            return name
    return None


_piper_cache: dict = {}


def piper_tts(text: str, style: str) -> tuple[bytes, str, None, str]:
    import io
    import wave

    from piper_tts import PiperVoice, SynthesisConfig

    name = piper_voice_for(style)
    if not name:
        raise VoiceProviderError("No licensed Piper voice installed for this style")
    if name not in _piper_cache:
        d = _voices_dir()
        _piper_cache[name] = PiperVoice.load(d / f"{name}.onnx", config_path=d / f"{name}.onnx.json")
    pace = next((v for k, v in PIPER_PACE.items() if style.startswith(k)), 1.0)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        _piper_cache[name].synthesize_wav(text, w, syn_config=SynthesisConfig(length_scale=pace, noise_scale=0.6,
                                                                              noise_w_scale=0.7, sentence_silence=0.22))
    data = buf.getvalue()
    if len(data) < 1000:
        raise VoiceProviderError("Piper produced no audio")
    return data, "wav", None, PIPER_VOICES[name]["license"]


def local_tts(text: str, style: str) -> tuple[bytes, str, None]:
    import pyttsx3

    engine = pyttsx3.init()
    gender = VOICE_STYLES.get(style, VOICE_STYLES["calm_narrator_m"])[4]
    voices = engine.getProperty("voices") or []
    pick = None
    for v in voices:
        name = (v.name or "").lower()
        if (gender == "female" and any(n in name for n in ("zira", "female", "hazel", "susan"))) or \
           (gender == "male" and any(n in name for n in ("david", "male", "mark", "george"))):
            pick = v.id
            break
    if pick:
        engine.setProperty("voice", pick)
    engine.setProperty("rate", 165 if "energetic" in style else 150)
    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        engine.save_to_file(text, path)
        engine.runAndWait()
        engine.stop()
        with open(path, "rb") as f:
            data = f.read()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    if len(data) < 1000:
        raise VoiceProviderError("Local SAPI voice produced no audio")
    return data, "wav", None


def openai_tts(text: str, style: str, key: str) -> tuple[bytes, str, None]:
    _, voice, instructions, _, _ = VOICE_STYLES.get(style, VOICE_STYLES["calm_narrator_m"])
    r = httpx.post("https://api.openai.com/v1/audio/speech", timeout=120, headers={"Authorization": f"Bearer {key}"},
                   json={"model": "gpt-4o-mini-tts", "voice": voice, "input": text, "instructions": instructions,
                         "response_format": "wav"})
    if r.status_code != 200:
        raise VoiceProviderError(f"OpenAI TTS {r.status_code}: {r.text[:300]}")
    return r.content, "wav", None


def elevenlabs_tts(text: str, style: str, key: str) -> tuple[bytes, str, list[dict]]:
    voice_id = VOICE_STYLES.get(style, VOICE_STYLES["calm_narrator_m"])[3]
    r = httpx.post(f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/with-timestamps", timeout=120,
                   headers={"xi-api-key": key}, params={"output_format": "mp3_44100_128"},
                   json={"text": text, "model_id": "eleven_multilingual_v2",
                         "voice_settings": {"stability": 0.45, "similarity_boost": 0.8, "style": 0.3}})
    if r.status_code != 200:
        raise VoiceProviderError(f"ElevenLabs {r.status_code}: {r.text[:300]}")
    j = r.json()
    al = j.get("alignment") or {}
    words, cur, start = [], "", None
    for ch, s, e in zip(al.get("characters", []), al.get("character_start_times_seconds", []),
                        al.get("character_end_times_seconds", [])):
        if ch.isspace():
            if cur:
                words.append({"word": cur, "start": start, "end": e})
            cur, start = "", None
        else:
            if start is None:
                start = s
            cur += ch
            last_end = e
    if cur:
        words.append({"word": cur, "start": start, "end": last_end})
    return base64.b64decode(j["audio_base64"]), "mp3", words


PROVIDERS = {
    "elevenlabs": ("ELEVENLABS_API_KEY", elevenlabs_tts, "elevenlabs:tts"),
    "openai": ("OPENAI_API_KEY", openai_tts, "openai:tts"),
}
AUTO_ORDER = ["elevenlabs", "openai"]
