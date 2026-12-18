"""Script engine: hook -> curiosity -> development -> pattern interrupt -> payoff -> engagement."""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from ..models import Idea, Script, StrategyLesson
from ..security import audit
from . import llm
from .app_settings import get_setting

WORDS_PER_SECOND = 2.6
CAMERAS = ["push_in", "drift_right", "pull_out", "drift_left", "push_in", "static"]
PURPOSES = ["hook", "curiosity", "development", "interrupt", "development", "payoff", "engagement"]


def _dur(text: str, minimum: float = 1.6) -> float:
    return round(max(minimum, len(text.split()) / WORDS_PER_SECOND + 0.35), 2)


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def normalise_scenes(scenes: list[dict], style: str) -> tuple[list[dict], float]:
    t = 0.0
    out = []
    for i, sc in enumerate(scenes):
        narration = (sc.get("narration") or "").strip()
        d = float(sc.get("duration") or _dur(narration))
        d = max(d, _dur(narration)) if narration else max(d, 1.5)
        out.append({
            "index": i, "start": round(t, 2), "duration": round(d, 2),
            "purpose": sc.get("purpose") or PURPOSES[min(i, len(PURPOSES) - 1)],
            "narration": narration, "on_screen_text": (sc.get("on_screen_text") or "").strip(),
            "visual_prompt": sc.get("visual_prompt") or "", "camera": sc.get("camera") or CAMERAS[i % len(CAMERAS)],
            "transition": sc.get("transition") or ("cut" if i == 0 else "fade"),
            "sfx": sc.get("sfx") or "", "style": sc.get("style") or style,
        })
        t += d
    return out, round(t, 1)


def _style_suffix(db: Session, style: str, brand_look: bool = True) -> str:
    look = (get_setting(db, "brand")["visual_language"]["look"] + " ") if brand_look else ""
    return f"{style}, vertical 9:16 composition, {look}No text, no logos, no real people's likeness."


def _offline_script(db: Session, idea: Idea) -> dict:
    style = idea.visual_style or "ultra-realistic cinematic storytelling"
    suffix = _style_suffix(db, style)
    concept_sents = _sentences(idea.concept) or [idea.concept]
    scenes = [
        {"purpose": "hook", "narration": idea.hook, "on_screen_text": idea.title.upper(),
         "visual_prompt": f"An arresting, slightly impossible opening image representing: {idea.title}. {suffix}",
         "camera": "push_in", "transition": "cut", "sfx": "low sub-bass hit on first frame"},
        {"purpose": "curiosity", "narration": "Here's what's actually happening.", "on_screen_text": "",
         "visual_prompt": f"Mysterious establishing shot hinting at the answer to: {idea.title}. {suffix}",
         "camera": "drift_right", "sfx": "soft riser"},
    ]
    for j, s in enumerate(concept_sents[:3]):
        scenes.append({"purpose": "development" if j != 1 else "interrupt", "narration": s, "on_screen_text": "",
                       "visual_prompt": f"Visual metaphor for: {s} {suffix}",
                       "camera": CAMERAS[(j + 2) % len(CAMERAS)], "transition": "whip" if j == 1 else "fade",
                       "sfx": "glitch stutter" if j == 1 else "subtle whoosh"})
    scenes.append({"purpose": "payoff", "narration": idea.payoff, "on_screen_text": "",
                   "visual_prompt": f"Emotional, awe-inspiring payoff image: {idea.payoff} {suffix}",
                   "camera": "pull_out", "sfx": "music swells then drops"})
    scenes.append({"purpose": "engagement", "narration": idea.comment_opportunity, "on_screen_text": idea.comment_opportunity,
                   "visual_prompt": f"Minimal dark question card background, faint haze. {suffix}",
                   "camera": "static", "sfx": "silence, single soft tone"})
    return {
        "title": idea.title, "hook": idea.hook,
        "alt_hooks": [f"Nobody told you this about {idea.title.lower()}.", f"Wait for the last line.",
                      f"This is going to change how you see {idea.territory or 'everything'}."],
        "scenes": scenes,
        "music_direction": "Dark ambient pulse (60–80 BPM) with a single swell at the payoff; must be licensed (see Settings > Audio library).",
        "editing_notes": "Hard cut on frame 1, no logo intro. Pattern interrupt at ~40% (whip + glitch). Captions word-by-word, max 3 words per line. End on a held question card for 1.5s to encourage rewatch/comment.",
        "tiktok_caption": f"{idea.hook} {idea.comment_opportunity}",
        "hashtags": ["#psychology", "#science", "#mindblown", "#didyouknow", "#learnontiktok"],
        "claims": [{"claim": s, "confidence": "verify", "source_hint": "Verify against a primary source before publishing", "needs_verification": True} for s in concept_sents[:3]],
        "voice_style": "calm intimate narrator",
    }


SCRIPT_SYSTEM = """You are an award-winning short-form scriptwriter and creative director for this brand:
{brand}
Brand voice: {voice}
Write scripts that are tight, visual and story-driven. Every sentence earns its place.
Framework: (A) irresistible first 1-2 seconds, no intro; (B) curiosity gap; (C) progressive reveals;
(D) at least one pattern interrupt (visual/audio/narrative change); (E) satisfying, surprising or thought-provoking payoff;
(F) natural engagement: a meaningful question or unresolved discussion, never begging for likes.
Rules: no fake facts, no fabricated quotes, no misleading claims; mark any uncertain claim. List every factual claim
for verification. Visual prompts must describe ONE coherent visual world for the whole video (consistent characters,
palette, lighting) and never depict real identifiable people. Return ONLY JSON."""

SCRIPT_PROMPT = """Idea: {title}
Concept: {concept}
Hook idea: {hook}
Storyline: {storyline}
Payoff: {payoff}
Visual style: {style}
Target duration: {duration}s (allowed 15-90). The voiceover is read at about 2.5 words per second, so write
{words_lo}-{words_hi} narration words in total across all scenes. Stay inside this word budget: a longer script makes a
longer video than the creator asked for.
Approach: {approach}
Lessons from this account's performance: {lessons}

Return JSON:
{{"title": str, "hook": str, "alt_hooks": [3 str],
 "scenes": [{{"purpose": "hook|curiosity|development|interrupt|payoff|engagement", "narration": str (voiceover line),
   "on_screen_text": str (short caption overlay or ""), "visual_prompt": str (detailed image/video generation prompt, 9:16),
   "camera": "push_in|pull_out|drift_left|drift_right|static", "transition": "cut|fade|whip|zoom", "sfx": str, "duration": float}}],
 "music_direction": str, "editing_notes": str, "tiktok_caption": str (<=150 chars), "hashtags": [3-6 str],
 "voice_style": str,
 "claims": [{{"claim": str, "confidence": "high|medium|low", "source_hint": str (where to verify), "needs_verification": bool}}]}}
Use 6-10 scenes."""


def generate_script(db: Session, idea: Idea, *, approach: dict | None = None, duration: int | None = None,
                    confirmed: bool = False, brand_look: bool = True) -> Script:
    """brand_look=False keeps the studio's own look out of image prompts (a Series has its own art style)."""
    style = (approach or {}).get("visual_style") or idea.visual_style or "ultra-realistic cinematic storytelling"
    if llm.available(db):
        brand = get_setting(db, "brand")
        lessons = db.query(StrategyLesson).filter_by(active=True).limit(10).all()
        lesson_text = "; ".join(l.insight for l in lessons) or "none yet"
        try:
            from . import analytics
            summ = analytics.summary(db)
            top = [f"“{r['hook'][:120]}” ({r['vs_baseline']}× median)" for r in summ["high_performers"][:3] if r.get("hook")]
            wins = [f"A/B winner on “{t['title']}”: variant {t['winner']} ({t['lift']}×)" for t in summ["ab_tests"] if t["significant"]][:3]
            if top or wins:
                lesson_text += " | Best-performing hooks on this account: " + "; ".join(top + wins)
        except Exception:
            pass
        res = llm.complete_json(
            db, system=SCRIPT_SYSTEM.format(brand=brand["positioning"], voice=brand["voice"]),
            prompt=SCRIPT_PROMPT.format(title=idea.title, concept=idea.concept, hook=idea.hook, storyline=idea.storyline,
                                        payoff=idea.payoff, style=style, duration=duration or idea.est_duration_s,
                                        words_lo=int((duration or idea.est_duration_s or 35) * 2.2),
                                        words_hi=int((duration or idea.est_duration_s or 35) * 2.6),
                                        approach=approach or "best judgement",
                                        lessons=lesson_text),
            tier="premium", max_tokens=8000, operation="script_generation", confirmed=confirmed, idea_id=idea.id)
        data, by = res.data, res.model
        suffix = _style_suffix(db, style, brand_look)
        for sc in data.get("scenes", []):
            if sc.get("visual_prompt") and "9:16" not in sc["visual_prompt"]:
                sc["visual_prompt"] += f" {suffix}"
    else:
        data, by = _offline_script(db, idea), "offline template (needs human review)"
    scenes, total = normalise_scenes(data.get("scenes", []), style)
    version = (max((s.version for s in idea.scripts), default=0) + 1)
    script = Script(
        idea_id=idea.id, version=version, title=data.get("title") or idea.title, hook=data.get("hook") or idea.hook,
        alt_hooks=data.get("alt_hooks", []), voiceover=" ".join(s["narration"] for s in scenes if s["narration"]),
        scenes=scenes, music_direction=data.get("music_direction", ""), editing_notes=data.get("editing_notes", ""),
        tiktok_caption=data.get("tiktok_caption", ""), hashtags=data.get("hashtags", []), claims=data.get("claims", []),
        duration_s=int(round(total)), visual_style=style, voice_style=data.get("voice_style", ""), generated_by=by)
    db.add(script)
    if idea.status in ("discovered", "researching"):
        idea.status = "approved"
    audit(db, "script.generate", "script", None, {"idea_id": idea.id, "by": by})
    db.commit()
    return script


def update_script(db: Session, script: Script, patch: dict) -> Script:
    for k in ("title", "hook", "alt_hooks", "music_direction", "editing_notes", "tiktok_caption", "hashtags", "claims", "status", "voice_style", "visual_style"):
        if k in patch:
            setattr(script, k, patch[k])
    if "scenes" in patch:
        script.scenes, total = normalise_scenes(patch["scenes"], script.visual_style)
        script.duration_s = int(round(total))
        script.voiceover = " ".join(s["narration"] for s in script.scenes if s["narration"])
    audit(db, "script.update", "script", script.id)
    db.commit()
    return script
