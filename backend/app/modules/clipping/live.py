"""Live stream clipping for HLS (.m3u8) streams the user owns or is authorised to record.

How it works
  - A recorder thread per stream (the job queue runs one job at a time, so a long recording can't live there).
  - Mindalgi downloads the stream's segments itself, checking every segment's host is public (FFmpeg never
    fetches from the network, so a playlist can't point it at private addresses). Encrypted streams are refused.
  - Every `live_segment_s` seconds of stream becomes a chunk: it is transcribed and scanned locally (Whisper,
    audio energy, laughter/applause) and its best moments become timestamped highlight markers, visible while
    the stream is still running. Each chunk is charged like analysis (per started minute); recording stops
    when the wallet, the plan's longest-source limit or its storage runs out.
  - When the stream ends (or the user stops it) the recording becomes one MP4, the visual scan runs and clip
    candidates are created from the transcript already made, without charging again.
"""
from __future__ import annotations

import logging
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx

from ... import tenancy
from ...db import SessionLocal
from ...models import Notification, utcnow
from ...security import audit
from ...services import billing, costs, credits, media, permissions
from ...services.app_settings import get_setting
from . import moments as clip_moments, signals as clip_signals, sources
from .models import ClipProject

log = logging.getLogger("mindalgi.clipping.live")
UA = {"User-Agent": "Mindalgi-Clipper/1.0"}
_stops: dict[int, threading.Event] = {}
_threads: dict[int, threading.Thread] = {}
_guard = threading.Lock()
_whisper_lock = threading.Lock()  # one transcription at a time from live recorders


class LiveError(sources.SourceError):
    pass


# ---------------------------------------------------------------- HLS
class Hls:
    """Fetches playlists and segments, re-checking that every host is public."""

    def __init__(self):
        self.client = httpx.Client(follow_redirects=False, timeout=httpx.Timeout(20, read=60), headers=UA)
        self._ok_hosts: set[str] = set()

    def get(self, url: str) -> httpx.Response:
        for _ in range(5):  # follow redirects by hand so each hop is checked
            host = urlparse(url).hostname or ""
            if host not in self._ok_hosts:
                sources.check_public_url(url)
                self._ok_hosts.add(host)
            r = self.client.get(url)
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                url = urljoin(url, r.headers["location"])
                continue
            r.raise_for_status()
            return r
        raise LiveError("Too many redirects")

    def media_playlist(self, url: str) -> tuple[str, str]:
        """Resolve a master playlist to its best variant (up to 1080p). Returns (url, text)."""
        r = self.get(url)
        text, url = r.text, str(r.url)
        info = sources.check_hls_playlist(text)
        if not info["master"]:
            return url, text
        best, best_key, best_audio = None, (-1, -1, -1), None
        lines = text.splitlines()
        separate_audio = {_attrs(x).get("GROUP-ID") for x in lines
                          if x.startswith("#EXT-X-MEDIA") and "TYPE=AUDIO" in x and "URI=" in x}
        for i, line in enumerate(lines):
            if line.startswith("#EXT-X-STREAM-INF") and i + 1 < len(lines):
                attrs = _attrs(line)
                h = int((attrs.get("RESOLUTION", "0x0").split("x") + ["0"])[1] or 0)
                # prefer video up to 1080p, then the highest bitrate
                key = (1 if h else 0, 1 if h <= 1080 else 0, int(attrs.get("BANDWIDTH", "0") or 0) if h <= 1080 else -h)
                if key > best_key:
                    best, best_key, best_audio = urljoin(url, lines[i + 1].strip()), key, attrs.get("AUDIO")
        if not best:
            raise LiveError("The stream playlist has no playable variant")
        if best_audio and best_audio in separate_audio:
            raise LiveError("This stream carries its audio as a separate track, which live recording doesn't "
                            "support yet. Use an encoder output with audio and video together (most OBS/RTMP-to-HLS "
                            "setups), or upload the recording.")
        r = self.get(best)
        sources.check_hls_playlist(r.text)
        return str(r.url), r.text

    def close(self):
        self.client.close()


def _attrs(line: str) -> dict:
    out, cur, q = {}, "", False
    body = line.split(":", 1)[1] if ":" in line else ""
    parts = []
    for ch in body:
        if ch == '"':
            q = not q
        if ch == "," and not q:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    for p in parts:
        if "=" in p:
            k, v = p.split("=", 1)
            out[k.strip().upper()] = v.strip().strip('"')
    return out


def parse_media(text: str, base: str) -> dict:
    sources.check_hls_playlist(text)
    seq, target, segs, dur, init = 0, 6.0, [], None, None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            seq = int(line.split(":", 1)[1])
        elif line.startswith("#EXT-X-TARGETDURATION:"):
            target = float(line.split(":", 1)[1])
        elif line.startswith("#EXT-X-MAP"):
            init = urljoin(base, _attrs(line).get("URI", ""))
        elif line.startswith("#EXTINF:"):
            dur = float(line.split(":", 1)[1].split(",")[0])
        elif line and not line.startswith("#"):
            segs.append({"seq": seq + len(segs), "url": urljoin(base, line), "dur": dur or target})
            dur = None
    return {"target": target, "segments": segs, "ended": "#EXT-X-ENDLIST" in text, "init": init}


def download_recorded(url: str, out: Path, cap_bytes: int, progress=lambda m: None) -> Path:
    """A finished HLS stream -> one local MP4 (segments fetched with host checks, remuxed locally)."""
    h = Hls()
    raw = out.with_suffix(".raw")
    try:
        murl, text = h.media_playlist(url)
        pl = parse_media(text, murl)
        if not pl["ended"]:
            raise LiveError("This stream is still live. Use Live recording to clip it while it runs.")
        if not pl["segments"]:
            raise LiveError("The stream has no segments")
        got = 0
        with open(raw, "wb") as f:
            if pl["init"]:
                f.write(h.get(pl["init"]).content)
            for k, s in enumerate(pl["segments"], 1):
                data = h.get(s["url"]).content
                got += len(data)
                if got > cap_bytes:
                    raise LiveError(f"The stream is larger than the {cap_bytes / 1e6:.0f} MB you have room for")
                f.write(data)
                progress(f"Downloading stream {k}/{len(pl['segments'])} ({got / 1e6:.0f} MB)")
        progress("Joining the stream into one video")
        media.run_ffmpeg(["-i", str(raw), "-c", "copy", "-movflags", "+faststart", str(out)], timeout=3600)
        return out
    except httpx.HTTPError as e:
        raise LiveError(f"Stream download failed: {e}") from e
    except media.MediaError as e:
        raise LiveError(f"Could not read the stream: {str(e)[-300:]}") from e
    finally:
        h.close()
        raw.unlink(missing_ok=True)


# ---------------------------------------------------------------- highlights
def markers_for_chunk(words: list[dict], energy: dict, events: list[dict], offset: float) -> list[dict]:
    """Best moments inside one chunk (times already offset to the whole stream)."""
    out = []
    if len(words) >= 25:
        res = clip_moments.find_moments(words, energy, None, events, min_len=10, max_len=40, max_clips=2, min_score=40)
        for c in res["clips"]:
            out.append({"t": round(offset + c["start"], 2), "end": round(offset + c["end"], 2),
                        "score": round(c["score"], 1), "type": c["type"], "text": c["text"][:400],
                        "title": c["copy"]["title"], "reasons": c["reasons"][:3]})
    bursts = energy.get("bursts", [])
    dur = len(energy.get("z") or []) * float(energy.get("hop") or 0.1) or 60.0
    # A reaction is rare. More than ~6 a minute is a steady sound (music beat, beeps, a tone), not a highlight.
    if len(bursts) > max(3, 6 * dur / 60):
        bursts = []
    for t in bursts[:3]:  # crowd/laughter/applause spikes even without speech
        if not any(abs(m["t"] - (offset + t)) < 8 for m in out):
            out.append({"t": round(offset + max(0.0, t - 8), 2), "end": round(offset + t + 6, 2), "score": 50.0,
                        "type": "Reaction", "text": "", "title": "Reaction spike", "reasons": ["Loud reaction in the audio"]})
    return out


# ---------------------------------------------------------------- control
def live_dir(pid: int) -> Path:
    d = media.media_root() / "live" / str(pid)
    d.mkdir(parents=True, exist_ok=True)
    return d


def running() -> int:
    with _guard:
        return sum(1 for t in _threads.values() if t.is_alive())


def start(db, project: ClipProject) -> None:
    cfg = get_setting(db, "clipping_platform")
    if running() >= int(cfg.get("live_max_concurrent", 2)):
        raise LiveError("The live recorder is busy with other streams right now. Try again in a few minutes.")
    ws = tenancy.current(db)
    with tenancy.unscoped(db):
        busy = db.query(ClipProject).filter(ClipProject.workspace_id == ws, ClipProject.status == "recording",
                                            ClipProject.id != project.id).count() if ws is not None else 0
    if busy:
        raise LiveError("This workspace is already recording a stream. Stop it first.")
    ev = threading.Event()
    t = threading.Thread(target=_run, args=(project.id, ws, ev), name=f"live-{project.id}", daemon=True)
    with _guard:
        _stops[project.id] = ev
        _threads[project.id] = t
    t.start()


def request_stop(project_id: int) -> bool:
    with _guard:
        ev = _stops.get(project_id)
    if ev:
        ev.set()
        return True
    return False


def stop_all() -> None:
    with _guard:
        evs = list(_stops.values())
    for ev in evs:
        ev.set()


def resume_after_restart() -> None:
    """Recordings interrupted by a restart are finished with whatever was recorded."""
    db = SessionLocal()
    try:
        with tenancy.unscoped(db):
            stuck = [(p.id, p.workspace_id) for p in db.query(ClipProject).filter(ClipProject.status == "recording")]
    finally:
        db.close()
    for pid, ws in stuck:
        threading.Thread(target=_finish_only, args=(pid, ws, "The server restarted during the recording"),
                         daemon=True).start()


# ---------------------------------------------------------------- the recorder
def _save(db, p: ClipProject, **live):
    p.live = {**(p.live or {}), **live}
    db.commit()


def _run(pid: int, ws: int | None, stop: threading.Event) -> None:
    db = SessionLocal()
    tenancy.scope(db, ws)
    h = Hls()
    reason = "Stream ended"
    try:
        p = db.get(ClipProject, pid)
        cfg = get_setting(db, "clipping_platform")
        seg_target = float(cfg.get("live_segment_s", 60))
        plan = billing.plan_for(db, ws) if ws is not None else None
        max_s = min(float(get_setting(db, "clipping")["max_source_minutes"]),
                    float(plan.max_clip_source_minutes) if plan else 1e9) * 60
        d = live_dir(pid)
        murl, text = h.media_playlist(p.source_url)
        pl = parse_media(text, murl)
        ext = ".mp4" if pl["init"] else ".ts"
        init = h.get(pl["init"]).content if pl["init"] else b""
        stream = d / f"stream{ext}"
        with open(stream, "wb") as f:
            f.write(init)
        # start at the live edge (last ~3 segments), not the whole DVR window
        last_seq = (pl["segments"][-4]["seq"] if len(pl["segments"]) > 4 else -1)
        chunk_no, chunk_dur, chunk_start, recorded = 0, 0.0, 0.0, 0.0
        chunk_path = d / f"chunk_{chunk_no:04d}{ext}"
        chunk_path.write_bytes(init)
        last_new = time.monotonic()
        _save(db, p, media_url=murl, started_at=utcnow().isoformat(), state="recording", segment_s=seg_target,
              recorded_s=0.0, markers=[], chunks_analysed=0, ended_reason=None)
        p.transcript = {"engine": None, "words": [], "events": [], "sentences": []}
        p.progress = "Recording · waiting for the first minute"
        db.commit()
        while True:
            new = [s for s in pl["segments"] if s["seq"] > last_seq]
            for s in new:
                data = h.get(s["url"]).content
                with open(stream, "ab") as f:
                    f.write(data)
                with open(chunk_path, "ab") as f:
                    f.write(data)
                last_seq, chunk_dur, recorded = s["seq"], chunk_dur + s["dur"], recorded + s["dur"]
                last_new = time.monotonic()
                if chunk_dur >= seg_target:
                    _analyse_chunk(db, p, chunk_path, chunk_start, chunk_dur)
                    chunk_no, chunk_start, chunk_dur = chunk_no + 1, chunk_start + chunk_dur, 0.0
                    chunk_path = d / f"chunk_{chunk_no:04d}{ext}"
                    chunk_path.write_bytes(init)
                if recorded >= max_s:
                    raise _Stop(f"Reached the {max_s / 60:.0f}-minute limit for one source")
            if new:
                p.progress = f"Recording · {recorded / 60:.1f} min · {len((p.live or {}).get('markers') or [])} highlight(s)"
                _save(db, p, recorded_s=round(recorded, 1))
            if pl["ended"]:
                raise _Stop("Stream ended")
            if stop.is_set():
                raise _Stop("Stopped by you")
            if time.monotonic() - last_new > max(45.0, 6 * pl["target"]):
                raise _Stop("No new video from the stream for a while, so it was treated as ended")
            stop.wait(max(1.0, min(pl["target"], 6.0) / 2))
            murl, text = h.media_playlist(p.source_url)
            pl = parse_media(text, murl)
    except _Stop as e:
        reason = str(e)
    except (credits.InsufficientCredits, costs.PlanLimit) as e:
        reason = f"Recording stopped: {e}"
    except Exception as e:  # noqa: BLE001
        log.exception("live recorder %s failed", pid)
        reason = f"Recording stopped by an error: {str(e)[:300]}"
        db.rollback()
    finally:
        h.close()
    try:
        p = db.get(ClipProject, pid)
        if chunk_dur_left := _leftover(pid):
            _analyse_chunk(db, p, chunk_dur_left[0], chunk_dur_left[1], chunk_dur_left[2])
    except Exception:  # noqa: BLE001 - the last partial chunk is best-effort
        db.rollback()
    finally:
        db.close()
        with _guard:
            _stops.pop(pid, None)
    _finish_only(pid, ws, reason)


class _Stop(Exception):
    pass


def _leftover(pid: int):
    """The last, partial chunk: (path, start, duration) if it holds at least 10 s."""
    d = live_dir(pid)
    chunks = sorted(d.glob("chunk_*"))
    if not chunks or chunks[-1].stat().st_size < 50_000:
        return None
    path = chunks[-1]
    try:
        dur = clip_signals.probe(path)["duration_s"] or 0
    except Exception:  # noqa: BLE001
        return None
    db = SessionLocal()
    try:
        with tenancy.unscoped(db):
            p = db.get(ClipProject, pid)
            start = float((p.live or {}).get("analysed_s") or 0)
    finally:
        db.close()
    return (path, start, dur) if dur >= 10 else None


def _analyse_chunk(db, p: ClipProject, path: Path, offset: float, dur: float) -> None:
    """Charge, transcribe and scan one chunk; append its words and highlight markers."""
    amount = credits.analysis_cost(db, dur)
    permissions.require_quota(db, tenancy.current(db), "storage_mb", path.stat().st_size / 1_048_576)
    credits.charge(db, amount, "analysis", f"Live clipping “{p.title[:50]}” ({dur / 60:.1f} min)",
                   "clip_project", p.id)
    p.credits_charged = round((p.credits_charged or 0) + amount, 2)
    db.commit()
    audio = clip_signals.load_audio(path)
    energy = clip_signals.audio_energy(audio)
    words, events, engine = [], [], None
    if len(audio) > clip_signals.SR:
        with _whisper_lock:
            tr = clip_signals.transcribe(audio, get_setting(db, "clipping").get("whisper_model", "base.en"))
        words, events, engine = tr["words"], tr["events"], tr["engine"]
    del audio
    new_markers = markers_for_chunk(words, energy, events, offset)
    tr_all = p.transcript or {"words": [], "events": []}
    tr_all["engine"] = engine or tr_all.get("engine")
    tr_all["words"] = (tr_all.get("words") or []) + [{**w, "s": round(w["s"] + offset, 3), "e": round(w["e"] + offset, 3)}
                                                      for w in words]
    tr_all["events"] = (tr_all.get("events") or []) + [{**e, "t": round(e["t"] + offset, 2)} for e in events] + \
        [{"t": round(offset + t, 2), "kind": "crowd"} for t in energy.get("bursts", [])]
    p.transcript = dict(tr_all)
    live = p.live or {}
    _save(db, p, markers=(live.get("markers") or []) + new_markers, chunks_analysed=int(live.get("chunks_analysed", 0)) + 1,
          analysed_s=round(offset + dur, 2))
    if new_markers:
        best = max(new_markers, key=lambda m: m["score"])
        db.add(Notification(title=f"Live highlight at {clip_moments.fmt_t(best['t'])}", body=best["title"][:200],
                            level="info", link=f"/clipping?project={p.id}"))
        db.commit()
    path.unlink(missing_ok=True)


def _finish_only(pid: int, ws: int | None, reason: str) -> None:
    """Turn the recording into a normal source and create clip candidates from the live transcript."""
    from . import service

    db = SessionLocal()
    tenancy.scope(db, ws)
    try:
        p = db.get(ClipProject, pid)
        if not p or p.status != "recording":
            return
        d = live_dir(pid)
        stream = next(iter(sorted(d.glob("stream.*"))), None)
        _save(db, p, state="finishing", ended_reason=reason, ended_at=utcnow().isoformat())
        p.progress = "Finishing the recording"
        db.commit()
        if not stream or stream.stat().st_size < 100_000:
            p.status, p.error, p.progress = "failed", f"{reason}. Nothing usable was recorded.", "Failed"
            _save(db, p, state="failed")
            return
        out = service.sources_dir() / f"live_{pid}_{utcnow():%Y%m%d%H%M%S}.mp4"
        media.run_ffmpeg(["-i", str(stream), "-c", "copy", "-movflags", "+faststart", str(out)], timeout=3600)
        shutil.rmtree(d, ignore_errors=True)
        p.status = "ingesting"
        db.commit()
        service.finish_ingest(db, p, out)
        # The transcript was made (and charged) while recording; add energy + visual signals and score it.
        words = (p.transcript or {}).get("words") or []
        audio = clip_signals.load_audio(out) if p.has_audio else None
        energy = clip_signals.audio_energy(audio) if audio is not None else {"hop": 0.1, "z": [], "onsets": []}
        del audio
        vis = clip_signals.visual_scan(out, p.duration_s or 0, lambda *_: None)
        events = sorted((p.transcript or {}).get("events") or [], key=lambda e: e["t"])
        cfg = {**get_setting(db, "clipping"), **(p.settings or {}), "use_ai": False}
        service._score_and_store(db, p, cfg, words, energy, vis, events, (p.transcript or {}).get("engine"),
                                 {"live": True}, False, lambda *_: None, lambda *_: None)
        _save(db, p, state="finished")
        n = len((p.live or {}).get("markers") or [])
        db.add(Notification(title=f"Live recording ready: {n} highlight(s)", body=f"{p.title[:120]} · {reason}",
                            level="action", link=f"/clipping?project={p.id}"))
        audit(db, "clip_project.live_finished", "clip_project", p.id,
              {"duration_s": p.duration_s, "markers": n, "reason": reason}, actor="system")
        db.commit()
    except Exception as e:  # noqa: BLE001
        log.exception("finishing live recording %s failed", pid)
        db.rollback()
        p = db.get(ClipProject, pid)
        if p:
            p.status, p.error, p.progress = "failed", f"{reason}. Finishing failed: {str(e)[:300]}", "Failed"
            db.commit()
    finally:
        db.close()
