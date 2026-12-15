"""AI Video Clipper orchestration: ingest -> analyse (credits) -> clip candidates -> variations / edits.

Where videos can come from (and why platform links are refused) is defined in sources.py.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from urllib.parse import urlparse

import httpx
from sqlalchemy.orm import Session

from ...models import Clip, ClipProject, utcnow
from ...security import audit
from ...services import costs, credits, llm, media
from . import moments as clip_moments, signals as clip_signals, sources
from ...services.app_settings import get_setting
from .sources import VIDEO_EXT
from .sources import SourceError as ClipError  # one error type for every "can't use this source" message

DEFAULT_EDIT = {
    "aspect": "9:16",           # 9:16|1:1|16:9
    "reframe": "auto",          # auto|track|center|fit
    "caption_style": "pop",     # pop|clean|karaoke|none
    "caption_position": "lower",  # lower|middle
    "caption_color": "#FFFFFF",
    "caption_highlight": "#00E0C6",
    "caption_scale": 1.0,       # 0.7 .. 1.4
    "caption_font": "",         # empty = the style's font
    "highlight_keywords": True,
    "remove_silence": True,
    "max_pause": 0.45,          # seconds of pause kept between phrases
    "remove_fillers": True,
    "zoom_cuts": True,          # alternate punch-in on jump cuts to hide them
    "hook_overlay": True,
    "progress_bar": True,
    "grade": "natural",         # natural|vivid|cinematic
    "logo": False,              # workspace logo overlay (Settings → Brand logo)
    "logo_position": "top-right",  # top-left|top-right|bottom-left|bottom-right
    "logo_size": 0.16,          # share of the frame width
    "logo_opacity": 0.9,
    "quality": "1080p",         # 720p|1080p
    "trim_start": 0.0,
    "trim_end": 0.0,
}


def sources_dir() -> Path:
    d = media.media_root() / "sources"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- ingest
def check_url(url: str) -> str:
    return sources.check_public_url(url)


def download(db: Session, project: ClipProject, progress=lambda m: None) -> Path:
    url = check_url(project.source_url or "")
    cap = int(get_setting(db, "clipping")["max_upload_mb"]) * 1024 * 1024
    if sources.is_hls(url):
        return _download_hls(db, url, cap, progress)
    sources.require(db, "direct_url")
    tmp = sources_dir() / f"{uuid.uuid4().hex}.part"
    with httpx.stream("GET", url, follow_redirects=True, timeout=httpx.Timeout(30, read=120),
                      headers={"User-Agent": sources.USER_AGENT}) as r:
        if r.status_code != 200:
            raise ClipError(f"Download failed: HTTP {r.status_code}")
        check_url(str(r.url))  # the redirect target must also be public
        ctype = r.headers.get("content-type", "").split(";")[0].lower()
        ext = Path(urlparse(str(r.url)).path).suffix.lower()
        if not (ctype.startswith("video/") or (ctype in ("application/octet-stream", "binary/octet-stream", "application/ogg", "")
                                                and ext in VIDEO_EXT)):
            raise ClipError(f"That link returned '{ctype or 'unknown'}', not a video file. Use a direct link to "
                            ".mp4/.mov/.webm/.mkv, or upload the file.")
        total = int(r.headers.get("content-length") or 0)
        if total and total > cap:
            raise ClipError(f"File is {total / 1e6:.0f} MB; the limit is {cap / 1e6:.0f} MB")
        got = 0
        with open(tmp, "wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                got += len(chunk)
                if got > cap:
                    raise ClipError(f"File exceeds the {cap / 1e6:.0f} MB limit")
                f.write(chunk)
                if total:
                    progress(f"Downloading {got / 1e6:.0f} / {total / 1e6:.0f} MB")
                else:
                    progress(f"Downloading {got / 1e6:.0f} MB")
    if ext not in VIDEO_EXT:
        ext = ".mp4"
    final = tmp.with_suffix(ext)
    tmp.replace(final)
    return final


def _download_hls(db: Session, url: str, cap: int, progress) -> Path:
    """A finished (recorded) HLS stream. Live streams are recorded by live.py instead."""
    from . import live

    sources.require(db, "hls")
    return live.download_recorded(url, sources_dir() / f"{uuid.uuid4().hex}.mp4", cap, progress)


# What Chrome, Edge, Firefox and Safari can all play in a <video> element.
PLAYABLE_EXT = {".mp4", ".m4v", ".mov", ".webm"}
PLAYABLE_VIDEO = {"h264", "vp8", "vp9", "av1"}
PLAYABLE_AUDIO = {None, "aac", "mp3", "opus", "vorbis"}


def needs_preview(path: Path, info: dict) -> bool:
    return not (path.suffix.lower() in PLAYABLE_EXT and info.get("video_codec") in PLAYABLE_VIDEO
                and info.get("audio_codec") in PLAYABLE_AUDIO)


def make_preview(db: Session, project: ClipProject) -> None:
    """A light H.264/AAC MP4 (max 720p) with the same timeline, only for watching in the browser."""
    src = media.abs_path(project.source_path)
    out = src.with_name(f"{src.stem}.preview.mp4")
    tmp = out.with_name(out.stem + ".part.mp4")
    try:
        media.run_ffmpeg(["-i", str(src), "-map", "0:v:0", "-map", "0:a:0?", "-vf", "scale=-2:'min(720,ih)'",
                          "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p",
                          "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(tmp)], timeout=3 * 3600)
        tmp.replace(out)
    except Exception:
        tmp.unlink(missing_ok=True)
        project.preview = "failed"
        db.commit()
        raise
    project.preview = media.rel(out)
    db.commit()


def delete_preview(project: ClipProject) -> None:
    if project.preview and project.preview not in ("pending", "failed"):
        media.abs_path(project.preview).unlink(missing_ok=True)


def finish_ingest(db: Session, project: ClipProject, path: Path) -> ClipProject:
    """Probe the file, make a thumbnail, compute the analysis credit estimate."""
    project.source_path = media.rel(path)
    project.size_bytes = path.stat().st_size
    try:
        info = clip_signals.probe(path)
    except Exception as e:  # noqa: BLE001
        raise ClipError(f"Could not read this video: {e}") from e
    if not info["duration_s"] or info["duration_s"] < 10:
        raise ClipError("Video is shorter than 10 seconds; nothing to clip")
    max_min = float(get_setting(db, "clipping")["max_source_minutes"])
    from ...services import billing
    from ... import tenancy

    plan = billing.plan_for(db, tenancy.current(db))
    if tenancy.current(db) is not None and plan.max_clip_source_minutes < max_min:
        max_min = float(plan.max_clip_source_minutes)
        where = f"the {plan.name} plan allows {max_min:g} min — upgrade for longer sources"
    else:
        where = "Settings → Clipping"
    if info["duration_s"] > max_min * 60:
        raise ClipError(f"Video is {info['duration_s'] / 60:.0f} min; {where}" if "plan" in where else
                        f"Video is {info['duration_s'] / 60:.0f} min; the limit is {max_min:g} min ({where})")
    project.duration_s = round(info["duration_s"], 2)
    project.fps = info["fps"]
    project.has_audio = info["has_audio"]
    thumb = path.with_suffix(".jpg")
    project.width, project.height = clip_signals.thumbnail(path, min(project.duration_s * 0.1, 30), thumb)
    project.thumbnail_path = media.rel(thumb)
    project.status = "ready"
    project.progress = "Ready to analyse"
    project.preview = "pending" if needs_preview(path, info) else None
    db.commit()
    if project.preview == "pending":
        from ... import worker

        worker.enqueue(db, "clip_preview", {"project_id": project.id}, max_attempts=1)
    return project


# ---------------------------------------------------------------- AI refinement (optional, paid)
AI_SYSTEM = """You are a senior short-form video editor. You are given candidate moments that an analysis
pipeline found in a long video, with their transcripts. Judge each one as a standalone TikTok clip for a viewer
who has never seen the full video. Reward: a hook in the first 3 seconds, a complete thought, a payoff,
emotion/reaction, novelty and shareability. Penalise: needing outside context, rambling, weak endings.
Write copy that is faithful to what is actually said: never invent facts, numbers, quotes or claims, and no
clickbait the clip does not deliver. Return JSON only."""


def ai_prompt(cands: list[dict], keywords: list[str]) -> str:
    items = [{"id": k, "start": round(c["start"], 1), "duration": round(c["dur"], 1), "rule_score": c["score"],
              "transcript": c["text"][:1100]} for k, c in enumerate(cands)]
    return ("Video keywords: " + ", ".join(keywords[:15]) + "\n\nCandidates:\n" + json.dumps(items, ensure_ascii=False)
            + """

For EVERY candidate return an object in a JSON array:
{"id": <id>, "virality": <0-10 integer>, "keep": <true|false>, "moment_type": "Hook|Story|Insight|Reaction|Q&A|Highlight",
 "why": "<one sentence: what makes it work or fail>",
 "hook_text": "<on-screen hook, max 7 words, drawn from the clip>",
 "title": "<max 70 chars>", "description": "<max 150 chars>", "hashtags": ["#tag", ... 3-5 relevant tags]}""")


def ai_estimate(db: Session, n: int) -> float:
    return llm.estimate(db, "premium", 1200 * n + 1500, 260 * n + 400)


def _ai_refine(db: Session, cands: list[dict], keywords: list[str], confirmed: bool) -> tuple[list[dict], str | None]:
    try:
        res = llm.complete_json(db, system=AI_SYSTEM, prompt=ai_prompt(cands, keywords), tier="premium",
                                max_tokens=260 * len(cands) + 400, operation="clip_rank", confirmed=confirmed,
                                effort="medium")
    except (llm.LLMError, costs.ConfirmationRequired, costs.BudgetExceeded) as e:
        return cands, f"Claude ranking skipped: {e}"
    data = res.data if isinstance(res.data, list) else (res.data or {}).get("candidates", [])
    by_id = {d.get("id"): d for d in data if isinstance(d, dict)}
    for k, c in enumerate(cands):
        d = by_id.get(k)
        if not d:
            continue
        v = max(0, min(10, int(d.get("virality", 5))))
        c["ai"] = {"virality": v, "keep": bool(d.get("keep", True)), "why": str(d.get("why", ""))[:300]}
        c["score"] = round(0.6 * c["score"] + 4.0 * v, 1)
        if d.get("moment_type"):
            c["type"] = str(d["moment_type"])[:20]
        if d.get("why"):
            c["reasons"] = [f"Claude: {d['why']}"] + c["reasons"]
        c["copy"] = {"title": str(d.get("title") or c["copy"]["title"])[:100],
                     "hook_text": str(d.get("hook_text") or c["copy"]["hook_text"])[:80],
                     "description": str(d.get("description") or c["copy"]["description"])[:300],
                     "hashtags": [h if h.startswith("#") else f"#{h}" for h in (d.get("hashtags") or c["copy"]["hashtags"])][:6],
                     "source": "ai"}
    return cands, None


# ---------------------------------------------------------------- analysis job
def analyse(db: Session, project: ClipProject, *, confirmed_ai: bool = False, rescore: bool = False,
            progress=lambda m: None) -> ClipProject:
    cfg = {**get_setting(db, "clipping"), **(project.settings or {})}
    src = media.abs_path(project.source_path)
    stage = {"name": "", "w0": 0.0, "w1": 1.0}

    def prog(frac: float, msg: str):
        pct = int(100 * (stage["w0"] + (stage["w1"] - stage["w0"]) * frac))
        project.progress = f"{pct}% · {msg}"
        progress(project.progress)
        db.commit()

    def set_stage(name, w0, w1):
        stage.update(name=name, w0=w0, w1=w1)
        prog(0, name)

    timings = {}
    t0 = utcnow()
    if rescore and project.transcript and project.signals:
        # Re-score with new settings from the stored transcript and signals (no re-transcription, no credits).
        words = project.transcript.get("words") or []
        energy = project.signals.get("energy") or {"hop": 0.1, "z": [], "onsets": []}
        vis = project.signals.get("vision") or {}
        events = sorted((project.transcript.get("events") or []), key=lambda e: e["t"])
        engine = project.transcript.get("engine")
        timings = {**((project.analysis or {}).get("timings") or {}), "rescored": True}
        return _score_and_store(db, project, cfg, words, energy, vis, events, engine, timings, confirmed_ai, prog, set_stage)
    set_stage("Extracting audio", 0.0, 0.04)
    audio = clip_signals.load_audio(src) if project.has_audio else None
    energy = clip_signals.audio_energy(audio) if audio is not None else {"hop": 0.1, "z": [], "db": [], "onsets": [], "silences": []}
    timings["audio_s"] = (utcnow() - t0).total_seconds()

    words, events, engine = [], [], None
    if audio is not None and len(audio) > clip_signals.SR:
        set_stage("Transcribing speech", 0.04, 0.62)
        t1 = utcnow()
        tr = clip_signals.transcribe(audio, cfg.get("whisper_model", "base.en"), prog)
        words, events, engine = tr["words"], tr["events"], tr["engine"]
        timings["transcribe_s"] = (utcnow() - t1).total_seconds()
    del audio

    set_stage("Scanning visuals (faces, motion, scene cuts)", 0.62, 0.94)
    t2 = utcnow()
    vis = clip_signals.visual_scan(src, project.duration_s or 0, prog)
    timings["vision_s"] = (utcnow() - t2).total_seconds()
    events = [e for e in events if e.get("kind") != "crowd"] + [{"t": t, "kind": "crowd"} for t in energy.get("bursts", [])]
    project.transcript = {"engine": engine, "words": words, "events": events, "sentences": []}
    return _score_and_store(db, project, cfg, words, energy, vis, events, engine, timings, confirmed_ai, prog, set_stage)


def _score_and_store(db, project, cfg, words, energy, vis, events, engine, timings, confirmed_ai, prog, set_stage):
    set_stage("Scoring moments", 0.94, 0.99)
    min_len, max_len = float(cfg["min_len"]), float(cfg["max_len"])
    max_clips, min_score = int(cfg["max_clips"]), float(cfg["min_score"])
    speech_rich = len(words) >= max(40, (project.duration_s or 0) / 60 * 25)
    if speech_rich:
        res = clip_moments.find_moments(words, energy, vis, events, min_len=min_len, max_len=max_len,
                                        max_clips=max_clips + (4 if cfg.get("use_ai") else 0), min_score=min_score)
    else:
        res = clip_moments.find_moments_visual(energy, vis, project.duration_s or 0, min_len=min_len,
                                               max_len=max_len, max_clips=max_clips, min_score=min_score)
    notes = list(res["notes"])
    cands = res["clips"]
    method = "rules" if speech_rich else "audio-visual"
    if cfg.get("use_ai") and cands and speech_rich:
        if llm.available(db):
            prog(0.5, "Asking Claude to rank candidates")
            cands, err = _ai_refine(db, cands, res["keywords"], confirmed_ai)
            if err:
                notes.append(err)
            else:
                method = "rules + Claude"
                cands = [c for c in cands if (c.get("ai") or {}).get("keep", True)] or cands
                cands.sort(key=lambda c: -c["score"])
        else:
            notes.append(f"Claude ranking skipped: {llm.offline_reason(db)}. Rule-based scoring was used.")
    cands = cands[:max_clips]

    # replace previous un-rendered candidates; keep rendered clips and user variations
    for old in db.query(Clip).filter(Clip.project_id == project.id, Clip.status == "candidate", Clip.variant_of.is_(None)).all():
        db.delete(old)
    for rank, c in enumerate(cands, 1):
        cp = c["copy"]
        db.add(Clip(project_id=project.id, rank=rank, start_s=round(c["start"], 3), end_s=round(c["end"], 3),
                    score=c["score"], score_breakdown={"parts": c["parts"], "detail": c["detail"],
                                                       "percentile": c.get("percentile"), "ai": c.get("ai")},
                    reasons=c["reasons"], moment_type=c["type"], transcript_text=c["text"], keywords=c["keywords"],
                    hook_text=cp["hook_text"], title=cp["title"], description=cp["description"],
                    hashtags=cp["hashtags"], copy_source=cp.get("source", "rules"), edit=dict(DEFAULT_EDIT)))
    project.transcript = {"engine": engine, "words": words, "events": events, "sentences": res["sentences"]}
    project.signals = {"energy": energy, "vision": vis}
    project.analysis = {"method": method, "notes": notes, "keywords": res["keywords"], "timings": timings,
                        "sentence_count": res["sentence_count"], "windows_scored": res["window_count"],
                        "face_ratio": vis.get("face_ratio"), "scene_cuts": len(vis.get("scene_cuts", [])),
                        "analysed_at": utcnow().isoformat(), "settings": {k: cfg[k] for k in
                                                                          ("min_len", "max_len", "max_clips", "min_score")}}
    project.status = "analysed"
    project.progress = f"Found {len(cands)} clip(s)"
    audit(db, "clip_project.analyse", "clip_project", project.id, {"clips": len(cands), "method": method}, actor="system")
    db.commit()
    return project


# ---------------------------------------------------------------- variations
def _snap(words: list[dict], t: float, side: str) -> float:
    if not words:
        return t
    if side == "start":
        cand = [w["s"] for w in words if abs(w["s"] - t) < 2.5]
    else:
        cand = [w["e"] for w in words if abs(w["e"] - t) < 2.5]
    return min(cand, key=lambda x: abs(x - t)) if cand else t


def make_variations(db: Session, clip: Clip) -> list[Clip]:
    """Three meaningfully different takes on the same moment."""
    project = db.get(ClipProject, clip.project_id)
    words = (project.transcript or {}).get("words") or []
    sents = (project.transcript or {}).get("sentences") or []
    inside = [s for s in sents if clip.start_s - 0.05 <= s["s"] and s["e"] <= clip.end_s + 0.05]
    out = []
    base = {k: getattr(clip, k) for k in ("project_id", "score", "score_breakdown", "reasons", "moment_type",
                                           "keywords", "hook_text", "title", "description", "hashtags", "copy_source")}
    # 1) Tight cut: the strongest ~15-25 s inside the moment (opening + highest-energy stretch)
    if len(inside) >= 3 and clip.end_s - clip.start_s > 28:
        energy = (project.signals or {}).get("energy") or {}
        best, best_e = None, -1e9
        for i in range(len(inside)):
            for j in range(i, len(inside)):
                d = inside[j]["e"] - inside[i]["s"]
                if d > 25:
                    break
                if d < 14:
                    continue
                e = float(clip_moments._energy_slice(energy, inside[i]["s"], inside[j]["e"]).mean())
                e += 0.6 if i == 0 else 0
                if e > best_e:
                    best, best_e = (inside[i]["s"], inside[j]["e"]), e
        if best:
            out.append(Clip(**base, variant_of=clip.id, variant_label="Tight cut", rank=clip.rank,
                            start_s=best[0], end_s=best[1], transcript_text=" ".join(
                                s["text"] for s in inside if best[0] <= s["s"] and s["e"] <= best[1]),
                            edit={**(clip.edit or DEFAULT_EDIT), "max_pause": 0.3, "zoom_cuts": True}))
    # 2) Cold open: start on the most quotable line, then the full moment plays from the top
    #    (implemented as a later start that drops the setup, snapped to a sentence boundary)
    if len(inside) >= 3:
        hooks = sorted(inside[1: max(2, len(inside) // 2)], key=lambda s: -len(clip_moments.EMOTION.findall(s["text"]))
                       - (1 if s["text"].rstrip().endswith("?") else 0))
        if hooks and hooks[0]["s"] - clip.start_s >= 3:
            a = _snap(words, hooks[0]["s"], "start")
            if clip.end_s - a >= 12:
                out.append(Clip(**base, variant_of=clip.id, variant_label="Skip the setup", rank=clip.rank,
                                start_s=a, end_s=clip.end_s, transcript_text=" ".join(
                                    s["text"] for s in inside if s["s"] >= a - 0.05),
                                edit={**(clip.edit or DEFAULT_EDIT)}))
    # 3) Alternate style: same cut, different look (helps A/B test the edit, not the content)
    alt_style = {"pop": "clean", "clean": "karaoke", "karaoke": "pop", "none": "pop"}
    e = {**(clip.edit or DEFAULT_EDIT)}
    e.update(caption_style=alt_style.get(e.get("caption_style", "pop"), "clean"),
             caption_position="middle" if e.get("caption_position") == "lower" else "lower",
             grade="vivid" if e.get("grade") == "natural" else "natural", zoom_cuts=not e.get("zoom_cuts", True))
    out.append(Clip(**base, variant_of=clip.id, variant_label="Alt style", rank=clip.rank, start_s=clip.start_s,
                    end_s=clip.end_s, transcript_text=clip.transcript_text, edit=e))
    for c in out:
        db.add(c)
    db.commit()
    return out


# ---------------------------------------------------------------- worker jobs
def run_job(db: Session, kind: str, p: dict, progress) -> dict:
    """Clip jobs never auto-retry (a retry would repeat long work); failures refund their credits."""
    from ...models import Notification
    from . import render as clip_render

    project = db.get(ClipProject, p["project_id"])
    clip = db.get(Clip, p["clip_id"]) if p.get("clip_id") else None
    if kind == "clip_preview":  # optional extra: a failure never touches the project's status or credits
        if project is None or not project.source_path:
            return {"skipped": True}
        progress("Making a browser preview")
        make_preview(db, project)
        return {"project_id": project.id, "preview": project.preview}
    try:
        if kind == "clip_ingest":
            project.status, project.progress = "ingesting", "Downloading"
            db.commit()

            def dl_prog(m):
                project.progress = m
                progress(m)
                db.commit()

            path = download(db, project, dl_prog)
            finish_ingest(db, project, path)
            db.add(Notification(title="Source video ready to analyse", body=project.title, level="info",
                                link=f"/clipping?project={project.id}"))
            db.commit()
            return {"project_id": project.id, "duration_s": project.duration_s}
        if kind == "clip_analyse":
            project.status, project.error = "analysing", None
            db.commit()
            analyse(db, project, confirmed_ai=p.get("confirmed_ai", False), rescore=p.get("rescore", False),
                    progress=progress)
            n = db.query(Clip).filter(Clip.project_id == project.id, Clip.variant_of.is_(None)).count()
            db.add(Notification(title=f"{n} clip(s) found in “{project.title[:60]}”", level="action",
                                link=f"/clipping?project={project.id}"))
            db.commit()
            return {"project_id": project.id, "clips": n}
        if kind == "clip_render":
            clip.status, clip.error = "rendering", None
            db.commit()
            v = clip_render.render_clip(db, clip, progress)
            db.add(Notification(title="Clip rendered — ready to review", body=clip.title or "", level="action",
                                link=f"/clipping?project={project.id}&clip={clip.id}"))
            db.commit()
            return {"clip_id": clip.id, "video_id": v.id}
        raise ValueError(kind)
    except Exception as e:  # noqa: BLE001
        db.rollback()
        project = db.get(ClipProject, p["project_id"])
        msg = f"{e}"[:1500]
        if kind == "clip_render":
            clip = db.get(Clip, p["clip_id"])
            clip.status, clip.error = "failed", msg
        else:
            project.status = "failed" if kind == "clip_ingest" else ("ready" if project.source_path else "failed")
            project.error = msg
            project.progress = "Failed"
        credits.refund(db, float(p.get("credits", 0)), f"Refund: {kind.replace('_', ' ')} failed",
                       "clip" if kind == "clip_render" else "clip_project", p.get("clip_id") or p["project_id"])
        db.commit()
        raise ValueError(msg) from e  # ValueError = permanent (no auto-retry)
