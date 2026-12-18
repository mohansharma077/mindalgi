"""FFmpeg production pipeline: scenes -> motion -> transitions -> grade -> animated captions -> mixed audio.

Output: 1080x1920, H.264 (High, yuv420p), AAC 48 kHz, configurable fps, +faststart, loudness -14 LUFS.
"""
from __future__ import annotations

import math
import re
import shutil
import uuid
from pathlib import Path

import numpy as np
from sqlalchemy.orm import Session

from ..models import Asset, Script, Video, utcnow
from ..providers import audio_synth
from ..security import audit
from . import costs, media
from .app_settings import get_setting

W, H = 1080, 1920
SR = 48000

SHOT_SLACK_S = 0.25  # see render_video: spare frames per shot so crossfade rounding can't end the picture early
EDIT_STYLES = {
    "cinematic": {"label": "Cinematic (slow push-ins, film grain, teal/violet grade)", "zoom": 0.12, "xfade": 0.45,
                  "grade": "eq=contrast=1.07:saturation=0.86:brightness=-0.015,colorbalance=rs=-0.03:bs=0.05:rh=0.04:bh=-0.03,vignette=PI/5,noise=alls=4:allf=t+u",
                  "caption_font": "Arial Black", "caption_size": 74, "accent": "&H00C6E000"},
    "punchy": {"label": "Punchy (faster motion, hard contrast, quick transitions)", "zoom": 0.2, "xfade": 0.2,
               "grade": "eq=contrast=1.16:saturation=1.08,vignette=PI/6",
               "caption_font": "Impact", "caption_size": 86, "accent": "&H0000E5FF"},
    "minimal": {"label": "Minimal (clean, gentle motion, no grain)", "zoom": 0.06, "xfade": 0.3,
                "grade": "eq=contrast=1.03:saturation=0.95",
                "caption_font": "Bahnschrift", "caption_size": 70, "accent": "&H00FF5C7C"},
}
XFADE = {"cut": ("fade", 0.04), "fade": ("fade", None), "whip": ("smoothleft", 0.22), "zoom": ("zoomin", 0.3),
         "slide": ("slideup", 0.3), "glitch": ("pixelize", 0.25), "dissolve": ("dissolve", 0.4), "flash": ("fadewhite", 0.2)}
MIN_SHOT = 0.9


class RenderError(Exception):
    pass


# ---------------------------------------------------------------- estimate
def estimate(db: Session, script: Script, animate: str = "none", video_mode: str | None = None) -> dict:
    from . import storyboard as sbs
    from ..providers import voice as vop

    mode = video_mode or {"none": "free", "hook": "hero", "all": "full"}.get(animate, "free")
    sb = sbs.ensure(db, script)
    est = sbs.estimate(db, script, sb, mode)
    voice_provider = media.resolve_provider(db, "voice")
    chars = sum(len(s.get("narration", "")) for s in script.scenes)
    voice_cost = 0.0 if voice_provider == "local" else costs.estimate_media(vop.PROVIDERS[voice_provider][2], chars / 1000)
    ai_rows = [r for r in est["shots"] if " t2v " in f" {r['produced_as']} " or " i2v " in f" {r['produced_as']} "]
    return {**est, "voice_provider": voice_provider, "voice_usd": round(voice_cost, 4),
            "scenes": len(script.scenes), "shot_count": len(est["shots"]), "animated_scenes": len(ai_rows),
            "video_usd": round(sum(r["usd"] for r in ai_rows), 4),
            "total_usd": round(est["total_usd"] + voice_cost, 4)}


# ---------------------------------------------------------------- captions
def _ass_time(t: float) -> str:
    t = max(0.0, t)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _ass_escape(s: str) -> str:
    return s.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def estimate_word_times(text: str, start: float, dur: float) -> list[dict]:
    words = text.split()
    if not words:
        return []
    weights = np.array([len(re.sub(r"\W", "", w)) + 2.5 for w in words], dtype=float)
    # pause after punctuation
    weights += np.array([2.0 if re.search(r"[.,!?;:]$", w) else 0 for w in words])
    spans = weights / weights.sum() * dur
    t, out = start, []
    for w, d in zip(words, spans):
        out.append({"word": w, "start": t, "end": t + d})
        t += d
    return out


def build_ass(scene_words: list[list[dict]], scenes: list[dict], style: dict,
              top_ranges: list[tuple[float, float]] | None = None, graphic_scenes: set[int] | None = None,
              cap: dict | None = None) -> str:
    """cap: a caption style (modules/series/catalog.CAPTION_STYLES); without one, the edit style's captions."""
    top_ranges = top_ranges or []
    graphic_scenes = graphic_scenes or set()
    f, size, accent = style["caption_font"], style["caption_size"], style["accent"]
    colour, outline, shadow, per_group, upper, highlight = "&H00FFFFFF", 6, 3, 3, True, "colour"
    if cap:
        f, size, accent = cap["font"], cap["size"], cap["accent"]
        colour, outline, shadow, per_group = cap["colour"], cap["outline"], cap["shadow"], cap["words"]
        upper, highlight = cap["upper"], cap["highlight"]
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{f},{size},{colour},&H00FFFFFF,&H00101010,&H96000000,-1,0,0,0,100,100,0,0,1,{outline},{shadow},2,90,90,600,1
Style: Hook,{f},{int(size*1.05)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,1,0,1,6,2,8,90,90,300,1
Style: CapTop,{f},{int(size*0.9)},{colour},&H00FFFFFF,&H00101010,&H96000000,-1,0,0,0,100,100,0,0,1,{outline},{shadow},8,90,90,200,1
Style: Question,Georgia,{int(size*0.95)},&H00F5F1E8,&H00FFFFFF,&H00000000,&H00000000,0,-1,0,0,100,100,0,0,1,0,0,5,110,110,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    for idx, (sc, words) in enumerate(zip(scenes, scene_words)):
        s0, s1 = sc["start"], sc["start"] + sc["duration"]
        if sc["purpose"] == "engagement" and sc.get("on_screen_text"):
            if idx not in graphic_scenes:  # the graphic already shows the question
                lines.append(f"Dialogue: 1,{_ass_time(s0 + 0.15)},{_ass_time(s1)},Question,,0,0,0,,{{\\fad(350,0)}}{_ass_escape(sc['on_screen_text'])}")
            continue
        if sc.get("on_screen_text") and idx not in graphic_scenes:
            lines.append(f"Dialogue: 1,{_ass_time(s0)},{_ass_time(min(s1, s0 + 2.8))},Hook,,0,0,0,,{{\\fad(0,250)\\fscx108\\fscy108\\t(0,250,\\fscx100\\fscy100)}}{_ass_escape(sc['on_screen_text'].upper())}")
        # word-by-word captions, groups of <=3 words, current word highlighted + pop
        groups, cur = [], []
        for w in words:
            cur.append(w)
            if len(cur) == per_group or re.search(r"[.!?,]$", w["word"]):
                groups.append(cur)
                cur = []
        if cur:
            groups.append(cur)
        for g in groups:
            st = "CapTop" if any(a <= g[0]["start"] < b for a, b in top_ranges) else "Cap"
            words_txt = [(_ass_escape(x["word"]).upper() if upper else _ass_escape(x["word"])) for x in g]
            if highlight == "none":  # the whole group at once, gently faded in
                lines.append(f"Dialogue: 0,{_ass_time(g[0]['start'])},{_ass_time(g[-1]['end'])},{st},,0,0,0,,"
                             f"{{\\fad(80,0)}}{' '.join(words_txt)}")
                continue
            for i, w in enumerate(g):
                end = g[i + 1]["start"] if i + 1 < len(g) else w["end"]
                parts = []
                for j, word in enumerate(words_txt):
                    if j != i:
                        parts.append(word)
                    elif highlight == "box":  # karaoke: the spoken word sits on a coloured block
                        parts.append(f"{{\\c&H00FFFFFF&\\3c{accent}\\bord16\\shad0}}{word}{{\\r}}")
                    elif highlight == "pop":
                        parts.append(f"{{\\fscx125\\fscy125\\t(0,120,\\fscx100\\fscy100)}}{word}{{\\r}}")
                    else:
                        parts.append(f"{{\\c{accent}\\fscx112\\fscy112\\t(0,90,\\fscx100\\fscy100)}}{word}{{\\r}}")
                lines.append(f"Dialogue: 0,{_ass_time(w['start'])},{_ass_time(end)},{st},,0,0,0,,{' '.join(parts)}")
    return head + "\n".join(lines) + "\n"


# ---------------------------------------------------------------- video filter
def _motion(camera: str, n: int, zoom: float) -> str:
    zc = "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    if camera == "pull_out":
        return f"z='{1 + zoom}-{zoom}*on/{n}':{zc}"
    if camera == "drift_right":
        return f"z='{1 + zoom * 0.8}':x='(iw-iw/zoom)*on/{n}':y='ih/2-(ih/zoom/2)'"
    if camera == "drift_left":
        return f"z='{1 + zoom * 0.8}':x='(iw-iw/zoom)*(1-on/{n})':y='ih/2-(ih/zoom/2)'"
    if camera == "tilt_up":
        return f"z='{1 + zoom * 0.9}':x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*(1-on/{n})'"
    if camera in ("orbit", "dolly_3d"):
        k = 1.0 if camera == "orbit" else 1.8
        return f"z='1+{zoom * k}*on/{n}':x='(iw-iw/zoom)/2*(1+0.7*sin(2*PI*on/{n}))':y='ih/2-(ih/zoom/2)'"
    if camera == "static":
        return f"z='1+{zoom * 0.25}*on/{n}':{zc}"
    return f"z='1+{zoom}*on/{n}':{zc}"  # push_in


def probe_duration(path: Path) -> float | None:
    try:
        media.run_ffmpeg(["-i", str(path)])
    except media.MediaError as e:
        m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", str(e))
        if m:
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    return None


def _shot_timeline(scenes: list[dict], shots: list[dict]) -> list[dict]:
    """Give each storyboard shot a concrete duration from its scene's (voice-driven) duration."""
    out = []
    for sc in scenes:
        grp = [dict(s) for s in shots if s["scene_index"] == sc["index"]] or [
            {"id": f"s{sc['index']}-0", "scene_index": sc["index"], "share": 1.0, "method": "image_motion",
             "shot_type": "medium", "camera": sc.get("camera", "push_in"), "transition_in": sc.get("transition", "fade"),
             "visual_prompt": sc.get("visual_prompt", ""), "motion_prompt": "", "graphic": None, "hero": False}]
        # merge shots that would be too short to read
        while len(grp) > 1 and min(sc["duration"] * g["share"] for g in grp) < MIN_SHOT:
            k = min(range(len(grp)), key=lambda i: grp[i]["share"])
            j = k - 1 if k > 0 else k + 1
            grp[j]["share"] += grp[k]["share"]
            grp.pop(k)
        tot = sum(g["share"] for g in grp) or 1
        t = sc["start"]
        for g in grp:
            g["duration"] = round(sc["duration"] * g["share"] / tot, 3)
            g["start"] = round(t, 3)
            t += g["duration"]
            out.append(g)
    # last shot absorbs rounding
    if out:
        end = scenes[-1]["start"] + scenes[-1]["duration"]
        out[-1]["duration"] = round(end - out[-1]["start"], 3)
    return out


def render_video(db: Session, video: Video, *, animate: str = "none", music_asset_id: int | None = None,
                 voice_style: str = "calm_narrator_m", confirmed: bool = True, progress=lambda m: None,
                 video_mode: str | None = None, caption_style: str | None = None, music_mood: str | None = None,
                 glitch: bool = False) -> Video:
    from . import storyboard as sbs
    from .motion_graphics import render_graphic

    mode = video_mode or video.video_mode or {"none": "free", "hook": "hero", "all": "full"}.get(animate, "free")
    script = db.get(Script, video.script_id)
    if not script or not script.scenes:
        raise RenderError("Script has no scenes")
    rs = get_setting(db, "render")
    fps = int(video.fps or rs["fps"])
    style = EDIT_STYLES.get(video.edit_style, EDIT_STYLES["cinematic"])
    work = media.media_root() / "work" / f"v{video.id}_{uuid.uuid4().hex[:6]}"
    work.mkdir(parents=True, exist_ok=True)
    log: list[str] = []
    video.status = "rendering"
    db.commit()
    scenes = [dict(s) for s in script.scenes]
    if video.variant != "A" and script.alt_hooks:
        # A/B variant: swap in an alternative hook line
        alt = script.alt_hooks[(ord(video.variant[0]) - ord("B")) % len(script.alt_hooks)]
        scenes[0]["narration"] = alt
    placeholder = False
    total_cost = 0.0

    # 1) voice per scene -> exact durations
    voices: list[np.ndarray | None] = []
    word_sets: list[list[dict]] = []
    for i, sc in enumerate(scenes):
        progress(f"Voice {i + 1}/{len(scenes)}")
        if not sc["narration"]:
            voices.append(None)
            word_sets.append([])
            continue
        a = media.voice_line(db, text=sc["narration"], style=voice_style, script_id=script.id, scene_index=i,
                             video_id=video.id, confirmed=confirmed)
        total_cost += a.cost_usd
        wav = media.to_wav48k(media.abs_path(a.path))
        raw = media.read_wav(wav)
        timings = (a.meta or {}).get("word_timings")
        if timings:
            x = raw
            word_sets.append(timings)
        else:
            x = media.trim_silence(raw)
            word_sets.append([])
        voices.append(x)
        need = len(x) / SR + 0.3
        sc["duration"] = round(max(need, 1.4), 2)  # voice length drives timing -> exact sync
    if scenes[-1]["purpose"] == "engagement":
        scenes[-1]["duration"] = round(scenes[-1]["duration"] + 1.3, 2)  # hold the question card
    t = 0.0
    for i, sc in enumerate(scenes):
        sc["start"] = round(t, 3)
        if voices[i] is not None:
            if word_sets[i]:
                word_sets[i] = [{"word": w["word"], "start": sc["start"] + w["start"], "end": sc["start"] + w["end"]} for w in word_sets[i]]
            else:
                word_sets[i] = estimate_word_times(sc["narration"], sc["start"] + 0.02, len(voices[i]) / SR)
        t += sc["duration"]
    total = round(t, 3)

    # 2) storyboard shots -> one video segment each
    sb = sbs.ensure(db, script)
    ai_ids = sbs.ai_shots(sb, mode)
    shots = _shot_timeline(scenes, sb["shots"])
    inputs: list[str] = []
    vf: list[str] = []
    methods_used: dict[str, int] = {}
    ai_seconds = 0.0
    top_ranges: list[tuple[float, float]] = []
    graphic_scenes: set[int] = set()
    for j, sh in enumerate(shots):
        progress(f"Shot {j + 1}/{len(shots)} ({sh['method']})")
        nxt = shots[j + 1]["transition_in"] if j + 1 < len(shots) else "cut"
        tname, tdur = XFADE.get(nxt, ("fade", None))
        tdur = tdur or style["xfade"]
        overlap = tdur if j + 1 < len(shots) else 0
        # spare frames at the end of every shot: lengths are rounded to whole frames, and without slack the rounding
        # adds up along the crossfade chain until one crossfade runs past its first input and the picture stops
        # early. The crossfade drops the spare frames; the final encode is cut to the narration with -t.
        clip_len = sh["duration"] + overlap + SHOT_SLACK_S
        sh["_xfade"] = (tname, tdur)
        produced = None
        if sh["method"] == "motion_graphic" and sh.get("graphic"):
            out_g = work / f"g{j}.mp4"
            render_graphic(sh["graphic"], clip_len, fps, out_g, seed=j + script.id)
            inputs += ["-i", str(out_g)]
            vf.append(f"[{j}:v]fps={fps},setsar=1,format=yuv420p,trim=duration={clip_len:.3f},setpts=PTS-STARTPTS[v{j}]")
            produced = f"motion graphic ({sh['graphic']['type']})"
            top_ranges.append((sh["start"], sh["start"] + sh["duration"]))
            if sh["start"] <= scenes[sh["scene_index"]]["start"] + 0.01:
                graphic_scenes.add(sh["scene_index"])
        else:
            img = None
            clip = None
            if sh["id"] in ai_ids:
                if sh["method"] == "i2v":
                    img = media.scene_image(db, prompt=sh["visual_prompt"] or script.title, style=script.visual_style,
                                            script_id=script.id, scene_index=sh["scene_index"], video_id=video.id, confirmed=confirmed)
                    total_cost += img.cost_usd if img.provider != "local" else 0
                clip, note = media.shot_clip(db, method=sh["method"], prompt=sh["motion_prompt"] or sh["visual_prompt"],
                                             image=img, duration=sh["duration"], script_id=script.id,
                                             scene_index=sh["scene_index"], video_id=video.id, confirmed=confirmed)
                log.append(f"shot {sh['id']}: {note}")
            if clip:
                total_cost += clip.cost_usd if not note.endswith("(cached, $0)") else 0
                src = probe_duration(media.abs_path(clip.path)) or clip_len
                slow = min(1.6, max(1.0, clip_len / src))  # gentle slow-mo before freezing the last frame
                inputs += ["-i", str(media.abs_path(clip.path))]
                vf.append(f"[{j}:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,"
                          f"setpts={slow:.3f}*(PTS-STARTPTS),fps={fps},tpad=stop_mode=clone:stop_duration={clip_len:.3f},"
                          f"trim=duration={clip_len:.3f},setpts=PTS-STARTPTS,format=yuv420p[v{j}]")
                produced = f"AI video ({(clip.meta or {}).get('mode', sh['method'])}, {clip.provider})"
                ai_seconds += sh["duration"]
            else:
                if img is None:
                    img = media.scene_image(db, prompt=sh["visual_prompt"] or script.title, style=script.visual_style,
                                            script_id=script.id, scene_index=sh["scene_index"], video_id=video.id, confirmed=confirmed)
                    total_cost += img.cost_usd if img.provider != "local" else 0
                placeholder |= img.is_placeholder
                n = max(2, math.ceil(clip_len * fps))
                cam = sh.get("camera") or "push_in"
                rot = ""
                if cam in ("orbit", "dolly_3d"):
                    amp = 0.025 if cam == "orbit" else 0.04
                    rot = f",scale=1188:2112,rotate='{amp}*sin(2*PI*t/{clip_len:.3f})':fillcolor=black,crop={W}:{H}"
                inputs += ["-i", str(media.abs_path(img.path))]
                vf.append(f"[{j}:v]scale=1620:2880:force_original_aspect_ratio=increase:flags=lanczos,crop=1620:2880,"
                          f"zoompan={_motion(cam, n, style['zoom'])}:d={n}:s={W}x{H}:fps={fps}{rot},setsar=1,format=yuv420p[v{j}]")
                produced = f"image motion ({cam})"
        sh["produced_as"] = produced
        methods_used[produced.split(" (")[0]] = methods_used.get(produced.split(" (")[0], 0) + 1
    n_inputs = len(shots)
    # 3) transitions between shots
    last = "v0"
    offset = 0.0
    for j in range(1, len(shots)):
        offset += shots[j - 1]["duration"]
        tname, tdur = shots[j - 1]["_xfade"]
        vf.append(f"[{last}][v{j}]xfade=transition={tname}:duration={tdur:.3f}:offset={offset:.3f}[x{j}]")
        last = f"x{j}"
    # 4) captions + grade
    from ..modules.series.catalog import CAPTION_STYLES

    cap = CAPTION_STYLES.get(caption_style or "")
    (work / "captions.ass").write_text(build_ass(word_sets, scenes, style, top_ranges, graphic_scenes, cap),
                                       encoding="utf-8")
    fx = ""
    if glitch:  # brief chromatic split + static every few seconds (the captions stay clean on top)
        on = "between(mod(t,2.9),0,0.14)+between(mod(t,7.3),0,0.09)"
        fx = (f",rgbashift=rh=-10:bh=10:rv=4:enable='{on}',noise=alls=28:allf=t:enable='{on}'")
    vf.append(f"[{last}]{style['grade']}{fx},ass=captions.ass,format=yuv420p[vout]")
    edit_profile = {"mode": mode, "shots": len(shots), "avg_shot_s": round(total / max(1, len(shots)), 2),
                    "methods": methods_used, "ai_video_seconds": round(ai_seconds, 1),
                    "transitions": sorted({sh["transition_in"] for sh in shots}), "storyboard_version": sb.get("version"),
                    "shot_list": [{"id": sh["id"], "start": sh["start"], "duration": sh["duration"],
                                   "produced_as": sh["produced_as"]} for sh in shots]}

    # 5) audio mix (numpy): voice + ducked music + sfx
    progress("Mixing audio")
    n_total = int(total * SR) + SR
    voice_track = np.zeros(n_total, dtype=np.float32)
    for sc, x in zip(scenes, voices):
        if x is None:
            continue
        a = int((sc["start"] + 0.02) * SR)
        voice_track[a:a + len(x)] += x[: max(0, n_total - a)]
    if music_asset_id:
        m_asset = db.get(Asset, music_asset_id)
        music = media.read_wav(media.to_wav48k(media.abs_path(m_asset.path)))
        reps = int(np.ceil(n_total / max(1, len(music))))
        music = np.tile(music, reps)[:n_total]
        fade = int(1.5 * SR)
        music[-fade:] *= np.linspace(1, 0, fade)
        log.append(f"music: library asset {m_asset.id} ({m_asset.license})")
    else:
        mood = music_mood or ("tense" if "myster" in (script.visual_style or "") else "dark")
        music = audio_synth.ambient_bed(n_total / SR, mood=mood, seed=script.id)[:n_total].astype(np.float32)
        log.append(f"music: procedurally generated original bed ({mood})")
    env = np.sqrt(np.convolve(voice_track ** 2, np.ones(2400) / 2400, mode="same"))
    duck = 1 - 0.65 * np.clip(env / 0.05, 0, 1)
    vol = float(rs.get("music_volume", 0.12))
    mix = voice_track + music * vol * 2.2 * duck
    for i, sc in enumerate(scenes):
        kind = audio_synth.sfx_for(sc.get("sfx", "")) or ("hit" if i == 0 else None)
        if kind:
            fx = audio_synth.sfx(kind, seed=i)
            a = int(max(0, sc["start"] - (1.2 if kind == "riser" else 0)) * SR)
            mix[a:a + len(fx)] += 0.35 * fx[: max(0, n_total - a)]
    peak = np.max(np.abs(mix)) or 1
    mix = mix / peak * 0.89
    (work / "mix.wav").write_bytes(audio_synth.to_wav_bytes(mix[: int(total * SR)]))

    # 6) encode
    progress("Encoding")
    out_dir = media.media_root() / "videos"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"video_{video.id}_{video.variant}_{uuid.uuid4().hex[:6]}.mp4"
    args = [*inputs, "-i", "mix.wav", "-filter_complex", ";".join(vf), "-map", "[vout]", "-map", f"{n_inputs}:a",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-preset", rs.get("preset", "medium"), "-crf", str(rs.get("crf", 21)), "-maxrate", "8M", "-bufsize", "16M", "-r", str(fps), "-g", str(fps * 2),
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", "-t", f"{total:.3f}", str(out)]
    (work / "ffmpeg_args.txt").write_text(" ".join(args), encoding="utf-8")
    try:
        media.run_ffmpeg(args, cwd=work)
    except media.MediaError as e:
        video.status = "failed"
        video.render_log = "\n".join(log + [str(e)])
        db.commit()
        raise RenderError(str(e)) from e
    thumb = out.with_suffix(".jpg")
    media.run_ffmpeg(["-ss", "0.6", "-i", str(out), "-frames:v", "1", "-q:v", "3", str(thumb)])
    v = validate(out)
    video.path = media.rel(out)
    video.thumbnail_path = media.rel(thumb)
    video.duration_s = v.get("duration")
    video.size_bytes = out.stat().st_size
    video.validation = v
    video.status = "rendered" if v["ok"] else "failed"
    video.uses_placeholder_media = placeholder
    video.cost_usd = round(total_cost, 4)
    video.video_mode = mode
    video.edit_profile = edit_profile
    video.render_log = "\n".join(log + [f"mode={mode} scenes={len(scenes)} shots={len(shots)} total={total:.2f}s fps={fps}"])
    audit(db, "video.render", "video", video.id, {"ok": v["ok"], "placeholder": placeholder}, actor="system")
    db.commit()
    shutil.rmtree(work, ignore_errors=True)
    return video


def _picture_seconds(path: Path) -> float | None:
    """How long the video stream really runs (stream copy, no decode)."""
    try:
        err = media.run_ffmpeg(["-i", str(path), "-map", "0:v:0", "-c", "copy", "-f", "null", "-"])
    except media.MediaError:
        return None
    t = re.findall(r"time=(\d+):(\d+):([\d.]+)", err)
    return int(t[-1][0]) * 3600 + int(t[-1][1]) * 60 + float(t[-1][2]) if t else None


def validate(path: Path, size_wh: tuple[int, int] = (1080, 1920)) -> dict:
    """Probe the output with ffmpeg and check it meets TikTok-friendly specs."""
    info = ""
    try:
        media.run_ffmpeg(["-i", str(path)])
    except media.MediaError as e:  # ffmpeg -i without output always "fails"; we just want the stderr
        info = str(e)
    checks = {}
    dur = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info)
    duration = int(dur.group(1)) * 3600 + int(dur.group(2)) * 60 + float(dur.group(3)) if dur else None
    vid = re.search(r"Video: (\w+).*?, (\d+)x(\d+).*?([\d.]+) fps", info)
    aud = re.search(r"Audio: (\w+).*?(\d+) Hz", info)
    checks["video_codec_h264"] = bool(vid and vid.group(1) == "h264")
    w, h = size_wh
    checks[f"resolution_{w}x{h}"] = bool(vid and vid.group(2) == str(w) and vid.group(3) == str(h))
    checks["audio_aac"] = bool(aud and aud.group(1) == "aac")
    checks["duration_3_to_600s"] = bool(duration and 3 <= duration <= 600)
    size = path.stat().st_size
    checks["size_under_287mb"] = size < 287 * 1024 * 1024
    pic = _picture_seconds(path)
    checks["picture_lasts_whole_video"] = bool(duration and pic is not None and pic >= duration - 0.5)
    return {"ok": all(checks.values()), "checks": checks, "duration": duration,
            "fps": float(vid.group(4)) if vid else None, "size_bytes": size, "checked_at": utcnow().isoformat()}
