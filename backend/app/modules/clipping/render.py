"""Render a clip candidate into a finished 1080x1920 TikTok video.

Shares the main engine's output spec, grading, loudness target, validation and Video/publishing model.

  1. Plan the cut: window -> keep-segments (silence + filler removal, snapped to word boundaries)
  2. Reframe to 9:16: speaker tracking from the face/lip-activity track (with hysteresis so the camera
     does not ping-pong), motion-centroid fallback, or a blurred-background "fit" for wide/screen content
  3. Optional punch-in zoom on every jump cut so cuts feel intentional
  4. Animated word-by-word captions with the current word and topic keywords highlighted, hook title card,
     progress bar
  5. Loudness-normalised audio (-14 LUFS), H.264 High / AAC 48 kHz, +faststart
"""
from __future__ import annotations

import re
import shutil
import uuid
from pathlib import Path

from sqlalchemy.orm import Session

from ...models import Clip, ClipProject, Video
from ...security import audit
from ...services import media
from . import moments as clip_moments
from ...services.app_settings import get_setting
from ...services.render import EDIT_STYLES, W, H, _ass_escape, _ass_time, validate

FPS = 30
GRADES = {"natural": "eq=saturation=1.03", "vivid": "eq=contrast=1.06:saturation=1.18,unsharp=5:5:0.35",
          "cinematic": EDIT_STYLES["cinematic"]["grade"]}


class ClipRenderError(Exception):
    pass


ASPECTS = {"9:16": (9, 16), "1:1": (1, 1), "16:9": (16, 9)}
LOGO_MARGIN = 0.035  # share of the frame width


def output_size(edit: dict) -> tuple[int, int]:
    """Output frame for the chosen format and quality (long side 1920 at 1080p, 1280 at 720p)."""
    aw, ah = ASPECTS.get(edit.get("aspect", "9:16"), (9, 16))
    short = 1080 if edit.get("quality", "1080p") == "1080p" else 720
    if aw == ah:
        return short, short
    return (short, _even(short * ah / aw)) if ah > aw else (_even(short * aw / ah), short)


def ass_colour(hex_rgb: str | None, default: str) -> str:
    """#RRGGBB -> ASS &H00BBGGRR."""
    if not hex_rgb or len(hex_rgb) != 7:
        return default
    r, g, b = hex_rgb[1:3], hex_rgb[3:5], hex_rgb[5:7]
    return f"&H00{b}{g}{r}".upper()


# ---------------------------------------------------------------- 1. cut plan
def _words_in(words: list[dict], a: float, b: float) -> list[dict]:
    return [w for w in words if w["e"] > a and w["s"] < b]


def plan_segments(project: ClipProject, clip: Clip) -> dict:
    edit = clip.edit or {}
    words = (project.transcript or {}).get("words") or []
    dur = project.duration_s or 0
    a = max(0.0, clip.start_s + float(edit.get("trim_start", 0) or 0))
    b = min(dur, clip.end_s + float(edit.get("trim_end", 0) or 0))
    # snap to word boundaries so we never cut a word in half
    ws = _words_in(words, a - 0.4, b + 0.4)
    if ws:
        a = min((w["s"] for w in ws if w["s"] >= a - 0.4), key=lambda s: abs(s - a), default=a)
        b = min((w["e"] for w in ws if w["e"] <= b + 0.4), key=lambda e: abs(e - b), default=b)
    if b - a < 3:
        raise ClipRenderError("Clip is shorter than 3 seconds after trimming")
    ws = _words_in(words, a, b)
    removed_fillers = 0
    if edit.get("remove_fillers", True):
        keep_ws = []
        for k, w in enumerate(ws):
            if clip_moments._norm_word(w["w"]) in clip_moments.FILLERS and (w["e"] - w["s"]) < 1.2:
                removed_fillers += 1
                continue
            keep_ws.append(w)
        ws = keep_ws
    segs: list[list[float]] = []
    if edit.get("remove_silence", True) and ws:
        max_pause = max(0.15, float(edit.get("max_pause", 0.45)))
        pre, post = 0.08, 0.16
        cur = [max(a, ws[0]["s"] - pre), ws[0]["e"] + post]
        for w in ws[1:]:
            if w["s"] - cur[1] <= max_pause - post:
                cur[1] = w["e"] + post
            else:
                segs.append(cur)
                cur = [w["s"] - pre, w["e"] + post]
        segs.append(cur)
        # keep the trailing beat after the last line (reaction / laugh) up to 0.6 s
        segs[-1][1] = min(b + 0.6, segs[-1][1] + 0.3, dur)
        # merge slivers and clamp
        merged: list[list[float]] = []
        for s in segs:
            s[0], s[1] = max(a - 0.1, s[0]), min(dur, s[1])
            if merged and (s[0] - merged[-1][1] < 0.12 or s[1] - s[0] < 0.35):
                merged[-1][1] = max(merged[-1][1], s[1])
            else:
                merged.append(s)
        segs = merged
    else:
        segs = [[a, b]]
    out_t, timeline = 0.0, []
    for s in segs:
        timeline.append({"src_a": round(s[0], 3), "src_b": round(s[1], 3), "out_a": round(out_t, 3)})
        out_t += s[1] - s[0]
    return {"segments": timeline, "output_s": round(out_t, 2), "window": [round(a, 3), round(b, 3)],
            "removed_s": round((b - a) - out_t, 2), "jump_cuts": max(0, len(timeline) - 1),
            "removed_fillers": removed_fillers, "words": ws}


# ---------------------------------------------------------------- 2. reframing
def choose_reframe(project: ClipProject, edit: dict, a: float, b: float) -> str:
    mode = edit.get("reframe", "auto")
    W0, H0 = project.width or 1920, project.height or 1080
    ow, oh = output_size(edit)
    if W0 / H0 <= ow / oh + 0.02:
        # the source is already as narrow as the output (or narrower): no sideways reframing to do
        return "fit" if W0 / H0 < ow / oh - 0.15 else "center"
    if mode != "auto":
        return mode
    vis = (project.signals or {}).get("vision") or {}
    samples = clip_moments._visual_slice(vis, a, b)
    if not samples:
        return "center"
    face = sum(1 for s in samples if s["f"]) / len(samples)
    if face >= 0.25:
        return "track"
    moving = sum(1 for s in samples if s.get("mcx") is not None and s["m"] > 0.01) / len(samples)
    return "track" if moving >= 0.5 else "fit"


def track_path(vis: dict, a: float, b: float) -> list[tuple[float, float, float]]:
    """Camera centre (cx, cy in 0..1) every 0.5 s: active speaker with hysteresis, smooth pans, hard cut on scene change."""
    samples = clip_moments._visual_slice(vis, a - 1.0, b + 1.0)
    cuts = vis.get("scene_cuts", [])
    if not samples:
        return [(a, 0.5, 0.42), (b, 0.5, 0.42)]
    cam_x, cam_y = None, 0.42
    target_x, target_y = 0.5, 0.42
    pending, pending_n, since_face = None, 0, 99
    path = []
    for s in samples:
        t = s["t"]
        cut_here = any(abs(t - c) <= 0.26 for c in cuts)
        faces = s["f"]
        if faces:
            since_face = 0

            def score(f):
                near = 0.25 if abs(f[0] - target_x) < 0.08 else 0.0
                return f[2] * 2.0 + min(f[3] * 25, 1.0) + near  # size + lip activity + stickiness

            best = max(faces, key=score)
            if abs(best[0] - target_x) < 0.08 or cam_x is None or cut_here:
                target_x, target_y, pending, pending_n = best[0], best[1], None, 0
            else:  # a different person: switch only if they stay the best choice for ~1.5 s
                if pending is not None and abs(pending - best[0]) < 0.1:
                    pending_n += 1
                else:
                    pending, pending_n = best[0], 1
                if pending_n >= 3:
                    target_x, target_y, pending, pending_n = best[0], best[1], None, 0
        else:
            since_face += 1
            if since_face > 4 and s.get("mcx") is not None and s["m"] > 0.012:
                target_x = 0.7 * target_x + 0.3 * s["mcx"]
        if cam_x is None or cut_here:
            cam_x, cam_y = target_x, target_y
        else:
            dx = target_x - cam_x
            if abs(dx) > 0.035:  # dead zone: small head movements do not move the camera
                cam_x += max(-0.09, min(0.09, dx * 0.45))
            cam_y += (target_y - cam_y) * 0.3
        path.append((t, cam_x, cam_y))
    return path


def _interp(path, t):
    if t <= path[0][0]:
        return path[0][1], path[0][2]
    for (t0, x0, y0), (t1, x1, y1) in zip(path, path[1:]):
        if t0 <= t <= t1:
            k = (t - t0) / max(1e-6, t1 - t0)
            return x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
    return path[-1][1], path[-1][2]


def _pw_linear_expr(points: list[tuple[float, float]]) -> str:
    """x(t) as a flat sum of clipped ramps (no deep nesting): x0 + sum slope_i * clip(t - t_i, 0, dt_i)."""
    if len(points) == 1:
        return f"{points[0][1]:.1f}"
    expr = [f"{points[0][1]:.1f}"]
    for (t0, x0), (t1, x1) in zip(points, points[1:]):
        dt = max(0.02, t1 - t0)
        if abs(x1 - x0) < 0.5:
            continue
        expr.append(f"{(x1 - x0) / dt:+.3f}*clip(t-{t0:.3f},0,{dt:.3f})")
    return "+".join(expr).replace("+-", "-").replace("++", "+")


def _even(x: float) -> int:
    return max(2, int(x) // 2 * 2)


# ---------------------------------------------------------------- 4. captions
KEYWORD_COLOUR = "&H0076E600"
CAPTION_STYLES = {
    "pop": {"font": "Arial Black", "size": 84, "outline": 7, "shadow": 2, "border": 1, "back": "&H80000000",
            "accent": "&H0000E5FF", "upper": True},
    "clean": {"font": "Bahnschrift", "size": 72, "outline": 16, "shadow": 0, "border": 3, "back": "&H8C000000",
              "accent": "&H00FF5C7C", "upper": False},
    "karaoke": {"font": "Segoe UI Black", "size": 80, "outline": 6, "shadow": 2, "border": 1, "back": "&H80000000",
                "accent": "&H00FFFFFF", "upper": True},
}


def _clean_word(w: str) -> str:
    w = w.strip().strip('"“”')
    return re.sub(r"[.,;:]+$", "", w)


def build_clip_ass(words: list[dict], timeline: list[dict], edit: dict, keywords: set[str], hook: str | None,
                   total: float, W: int = W, H: int = H) -> str:
    style_name = edit.get("caption_style", "pop")
    st = dict(CAPTION_STYLES.get(style_name, CAPTION_STYLES["pop"]))
    k = min(W, H) / 1080 * max(0.7, min(1.4, float(edit.get("caption_scale") or 1.0)))
    if edit.get("caption_font"):
        st["font"] = edit["caption_font"]
    if edit.get("caption_highlight"):
        st["accent"] = ass_colour(edit["caption_highlight"], st["accent"])
    white = ass_colour(edit.get("caption_color"), "&H00FFFFFF")
    lower = edit.get("caption_position", "lower") == "lower"
    align, margin_v = (2, int(H * (0.29 if H > W * 1.2 else 0.12))) if lower else (5, 0)
    side = int(80 * W / 1080) if H > W else int(W * 0.12)
    hook_size, hook_margin = int(62 * min(W, H) / 1080), int(H * (0.13 if H > W * 1.2 else 0.08))
    st["size"], st["outline"] = int(st["size"] * k), max(1, int(st["outline"] * k))
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{st['font']},{st['size']},{white},&H00A8A8A8,&H00101010,{st['back']},-1,0,0,0,100,100,1,0,{st['border']},{st['outline']},{st['shadow']},{align},{side},{side},{margin_v},1
Style: Hook,Arial Black,{hook_size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H50000000,-1,0,0,0,100,100,1,0,3,{max(6, int(18 * k))},0,8,{side},{side},{hook_margin},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    if hook and edit.get("hook_overlay", True):
        lines.append(f"Dialogue: 2,{_ass_time(0.05)},{_ass_time(min(3.2, total))},Hook,,0,0,0,,"
                     f"{{\\fad(120,250)\\fscx92\\fscy92\\t(0,180,\\fscx100\\fscy100)}}{_ass_escape(hook.upper())}")
    if style_name == "none":
        return head + "\n".join(lines) + "\n"
    # map words to output time
    mapped = []
    for seg in timeline:
        for w in words:
            if w["s"] >= seg["src_a"] - 0.05 and w["e"] <= seg["src_b"] + 0.05:
                s = seg["out_a"] + max(0.0, w["s"] - seg["src_a"])
                e = seg["out_a"] + min(seg["src_b"], w["e"]) - seg["src_a"]
                if e - s > 0.02:
                    mapped.append({"w": w["w"], "s": s, "e": e, "seg": seg["out_a"]})
    groups, cur = [], []
    for k, w in enumerate(mapped):
        if cur and (len(cur) >= 3 or w["seg"] != cur[-1]["seg"] or w["s"] - cur[-1]["e"] > 0.35
                    or sum(len(x["w"]) for x in cur) + len(w["w"]) > 18):
            groups.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.!?]$", w["w"]):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    for gi, g in enumerate(groups):
        g_end = g[-1]["e"]
        nxt = groups[gi + 1][0]["s"] if gi + 1 < len(groups) else total
        g_end = min(nxt, g_end + 0.5)
        disp = [(_clean_word(x["w"]).upper() if st["upper"] else _clean_word(x["w"])) for x in g]
        is_kw = [clip_moments._norm_word(x["w"]) in keywords for x in g]
        if style_name == "karaoke":
            parts = []
            for x, d, kw in zip(g, disp, is_kw):
                cs = max(1, int(round((x["e"] - x["s"]) * 100)))
                colour = f"\\1c{KEYWORD_COLOUR}" if kw else ""
                parts.append(f"{{\\kf{cs}{colour}}}{_ass_escape(d)}{{\\1c{white}&}}")
            lead = max(0, int(round((g[0]["s"] - g[0]["s"]) * 100)))
            lines.append(f"Dialogue: 0,{_ass_time(g[0]['s'])},{_ass_time(g_end)},Cap,,0,0,0,,"
                         f"{{\\k{lead}\\fad(60,60)}}" + " ".join(parts))
            continue
        for i, x in enumerate(g):
            start = x["s"]
            end = g[i + 1]["s"] if i + 1 < len(g) else g_end
            if end - start < 0.03:
                continue
            parts = []
            for j, (d, kw) in enumerate(zip(disp, is_kw)):
                if j == i:
                    pop = "\\fscx112\\fscy112\\t(0,90,\\fscx100\\fscy100)" if j == i else ""
                    parts.append(f"{{\\1c{st['accent']}{pop}}}{_ass_escape(d)}{{\\1c{white}&\\fscx100\\fscy100}}")
                elif kw and edit.get("highlight_keywords", True):
                    parts.append(f"{{\\1c{KEYWORD_COLOUR}}}{_ass_escape(d)}{{\\1c{white}&}}")
                else:
                    parts.append(_ass_escape(d))
            fade = "{\\fad(50,0)}" if i == 0 else ""
            lines.append(f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Cap,,0,0,0,,{fade}" + " ".join(parts))
    return head + "\n".join(lines) + "\n"


# ---------------------------------------------------------------- render
def _logo_path(db: Session) -> Path | None:
    rel = (get_setting(db, "clipping_brand") or {}).get("logo_path")
    path = media.abs_path(rel) if rel else None
    return path if path and path.exists() else None


def render_clip(db: Session, clip: Clip, progress=lambda m: None) -> Video:
    project = db.get(ClipProject, clip.project_id)
    src = media.abs_path(project.source_path)
    if not src.exists():
        raise ClipRenderError("Source video file is missing")
    edit = {**(clip.edit or {})}
    plan = plan_segments(project, clip)
    timeline, total = plan["segments"], plan["output_s"]
    a, b = plan["window"]
    reframe = choose_reframe(project, edit, a, b)
    W0, H0 = _even(project.width or 1920), _even(project.height or 1080)
    W, H = output_size(edit)
    vis = (project.signals or {}).get("vision") or {}
    rs = get_setting(db, "render")
    work = media.media_root() / "work" / f"clip_{clip.id}_{uuid.uuid4().hex[:6]}"
    work.mkdir(parents=True, exist_ok=True)
    progress("Planning cuts and reframing")

    base = max(0.0, timeline[0]["src_a"] - 1.0)
    span = timeline[-1]["src_b"] - base + 1.0
    # crop window with the output's shape
    if W0 / H0 > W / H:
        cw, ch = _even(H0 * W / H), H0
    else:
        cw, ch = W0, min(H0, _even(W0 * H / W))
    path = track_path(vis, a, b) if reframe == "track" else None
    if reframe == "center" and vis:  # static crop, but centred on where people are, if anyone is
        fx = [f[0] for s in clip_moments._visual_slice(vis, a, b) for f in s["f"]]
        static_cx = sorted(fx)[len(fx) // 2] if fx else 0.5
    else:
        static_cx = 0.5
    zoom_on = bool(edit.get("zoom_cuts", True)) and reframe in ("track", "center")
    fc, vlabels, alabels = [], [], []
    zoom_log = []
    for k, seg in enumerate(timeline):
        sa, sb = seg["src_a"] - base, seg["src_b"] - base
        d = seg["src_b"] - seg["src_a"]
        z = 1.12 if (zoom_on and k % 2 == 1) else 1.0
        zoom_log.append(z)
        v = f"[0:v]trim=start={sa:.3f}:end={sb:.3f},setpts=PTS-STARTPTS,fps={FPS}"
        if reframe == "fit":
            fc.append(f"{v},split[f{k}][b{k}]")
            bw, bh = _even(W / 4), _even(H / 4)
            fc.append(f"[b{k}]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},boxblur=10:2,"
                      f"scale={W}:{H},eq=brightness=-0.06:saturation=0.85[bb{k}]")
            fc.append(f"[f{k}]scale={W}:{H}:force_original_aspect_ratio=decrease,setsar=1[fs{k}]")
            fc.append(f"[bb{k}][fs{k}]overlay=(W-w)/2:(H-h)/2,setsar=1[v{k}]")
        else:
            zw, zh = _even(cw / z), _even(ch / z)
            if path:
                pts, ys = [], []
                t = 0.0
                while t <= d + 0.25:
                    cx, cy = _interp(path, seg["src_a"] + t)
                    pts.append((t, max(0.0, min(W0 - zw, cx * W0 - zw / 2))))
                    ys.append(cy)
                    t += 0.5
                xexpr = _pw_linear_expr(pts)
                cy = sum(ys) / len(ys)
            else:
                xexpr = f"{max(0.0, min(W0 - zw, static_cx * W0 - zw / 2)):.1f}"
                cy = 0.42
            y = max(0.0, min(H0 - zh, cy * H0 - zh * 0.42)) if zh < H0 else 0
            fc.append(f"{v},crop=w={zw}:h={zh}:x='{xexpr}':y={y:.1f},scale={W}:{H}:flags=lanczos,setsar=1[v{k}]")
        if project.has_audio:
            fade_out = max(0.0, d - 0.015)
            fc.append(f"[0:a]atrim=start={sa:.3f}:end={sb:.3f},asetpts=PTS-STARTPTS,"
                      f"afade=t=in:d=0.012,afade=t=out:st={fade_out:.3f}:d=0.015[a{k}]")
        else:
            fc.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={d:.3f}[a{k}]")
        vlabels.append(f"[v{k}]")
        alabels.append(f"[a{k}]")
    n = len(timeline)
    fc.append("".join(f"{v}{a_}" for v, a_ in zip(vlabels, alabels)) + f"concat=n={n}:v=1:a=1[vc][ac]")

    kw = set((clip.keywords or [])) | set(((project.analysis or {}).get("keywords") or [])[:15])
    (work / "captions.ass").write_text(
        build_clip_ass(plan["words"], timeline, edit, kw, edit.get("hook_text") or clip.hook_text, total, W, H),
        encoding="utf-8")
    grade = GRADES.get(edit.get("grade", "natural"), GRADES["natural"])
    bar = (f",drawbox=x=0:y=0:w='iw*t/{total:.3f}':h={max(4, int(10 * H / 1920))}:color=0x00E0C6@0.9:t=fill"
           if edit.get("progress_bar", True) else "")
    logo = _logo_path(db) if edit.get("logo") else None
    if logo:
        lw = _even(W * max(0.06, min(0.35, float(edit.get("logo_size") or 0.16))))
        m = int(W * LOGO_MARGIN)
        pos = edit.get("logo_position", "top-right")
        x = f"{m}" if "left" in pos else f"W-w-{m}"
        y = f"{m + (max(4, int(10 * H / 1920)) if edit.get('progress_bar', True) else 0)}" if "top" in pos else f"H-h-{m}"
        op = max(0.2, min(1.0, float(edit.get("logo_opacity") or 0.9)))
        fc.append(f"[vc]{grade},ass=captions.ass{bar}[vg]")
        fc.append(f"[1:v]scale={lw}:-2,format=rgba,colorchannelmixer=aa={op:.2f}[lg]")
        fc.append(f"[vg][lg]overlay=x={x}:y={y}:format=auto,format=yuv420p[vout]")
    else:
        fc.append(f"[vc]{grade},ass=captions.ass{bar},format=yuv420p[vout]")
    fc.append("[ac]highpass=f=70,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[aout]")
    (work / "graph.txt").write_text(";\n".join(fc), encoding="utf-8")

    out_dir = media.media_root() / "videos"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"clip_{clip.id}_{uuid.uuid4().hex[:6]}.mp4"
    progress(f"Encoding {total:.1f}s clip ({n} segment(s), {reframe} reframe)")
    logo_in = ["-loop", "1", "-i", str(logo)] if logo else []
    args = ["-ss", f"{base:.3f}", "-t", f"{span:.3f}", "-i", str(src), *logo_in, "-/filter_complex", "graph.txt",
            "-map", "[vout]", "-map", "[aout]", "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-preset", rs.get("preset", "medium"), "-crf", str(rs.get("crf", 21)), "-maxrate", "10M", "-bufsize", "20M",
            "-r", str(FPS), "-g", str(FPS * 2), "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-shortest", "-movflags", "+faststart", str(out)]
    try:
        media.run_ffmpeg(args, cwd=work, timeout=3600)
    except media.MediaError as e:
        shutil.rmtree(work, ignore_errors=True)
        raise ClipRenderError(str(e)[-1500:]) from e
    thumb = out.with_suffix(".jpg")
    media.run_ffmpeg(["-ss", f"{min(1.0, total / 3):.2f}", "-i", str(out), "-frames:v", "1", "-q:v", "3", "-update", "1",
                      str(thumb)])
    val = validate(out, (W, H))
    video = Video(source="clip", clip_id=clip.id, script_id=None, idea_id=None,
                  variant=(clip.variant_label or "Original")[:20], edit_style=f"clip:{edit.get('caption_style', 'pop')}",
                  path=media.rel(out), thumbnail_path=media.rel(thumb), duration_s=val.get("duration"),
                  size_bytes=out.stat().st_size, validation=val, status="rendered" if val["ok"] else "failed",
                  uses_placeholder_media=False, ai_generated=False, cost_usd=0.0, video_mode="clip", fps=FPS,
                  edit_profile={"mode": "clip", "reframe": reframe, "segments": n, "jump_cuts": plan["jump_cuts"],
                                "removed_s": plan["removed_s"], "removed_fillers": plan["removed_fillers"],
                                "zooms": sum(1 for z in zoom_log if z > 1), "caption_style": edit.get("caption_style"),
                                "aspect": edit.get("aspect", "9:16"), "size": [W, H], "logo": bool(logo),
                                "source_window": plan["window"], "shots": n,
                                "avg_shot_s": round(total / max(1, n), 2)},
                  render_log=f"clip={clip.id} window={a:.2f}-{b:.2f} out={total:.2f}s segments={n} reframe={reframe}")
    db.add(video)
    db.flush()
    clip.video_id = video.id
    clip.status = "rendered" if val["ok"] else "failed"
    clip.error = None if val["ok"] else "Output failed validation"
    clip.render_info = {k: video.edit_profile[k] for k in ("reframe", "segments", "jump_cuts", "removed_s",
                                                            "removed_fillers", "zooms", "aspect", "size", "logo")} | {"output_s": total}
    audit(db, "clip.render", "clip", clip.id, {"video_id": video.id, "ok": val["ok"]}, actor="system")
    db.commit()
    shutil.rmtree(work, ignore_errors=True)
    return video
