"""Viral idea generator: research cycle -> scored, de-duplicated ideas with creative approaches."""
from __future__ import annotations

import hashlib
import random
import re

from sqlalchemy.orm import Session

from ..models import Idea, ResearchCycle, StrategyLesson, TrendSignal, utcnow
from ..security import audit
from . import costs, credits, llm, trends
from .app_settings import get_setting
from .idea_bank import IDEA_BANK

SCORE_DIMENSIONS = ["audience_demand", "novelty", "hook_potential", "emotional_impact",
                    "visual_potential", "competition", "shareability", "production_feasibility"]
# Competition is inverted (more competition = worse). Weights sum to 1.
WEIGHTS = {"audience_demand": 0.17, "novelty": 0.14, "hook_potential": 0.17, "emotional_impact": 0.12,
           "visual_potential": 0.12, "competition": 0.08, "shareability": 0.12, "production_feasibility": 0.08}

VISUAL_STYLES = [
    "ultra-realistic cinematic storytelling", "surreal dreamlike environments", "dark atmospheric mysteries",
    "premium 3D animation", "hyper-detailed macro cinematography", "futuristic environments",
    "psychological visual metaphors", "smooth motion graphics", "immersive science visualisations",
    "stylised documentary sequences",
]

STOP = {"the", "a", "an", "of", "in", "your", "you", "is", "it", "to", "and", "that", "this", "for", "on", "are", "why", "what", "how"}


def opportunity_score(scores: dict) -> float:
    total = 0.0
    for dim, w in WEIGHTS.items():
        v = float(scores.get(dim, 5))
        v = max(0.0, min(10.0, v))
        total += w * ((10 - v) if dim == "competition" else v)
    return round(total * 10, 1)  # 0-100


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOP and len(t) > 2}


def fingerprint(title: str) -> str:
    return hashlib.sha256(" ".join(sorted(_tokens(title))).encode()).hexdigest()


def is_duplicate(title: str, concept: str, existing: list[tuple[str, str]], threshold: float = 0.55) -> bool:
    a = _tokens(title + " " + concept[:120])
    if not a:
        return False
    for t, c in existing:
        b = _tokens(t + " " + c[:120])
        if b and len(a & b) / len(a | b) >= threshold:
            return True
    return False


def _existing(db: Session) -> list[tuple[str, str]]:
    return [(i.title, i.concept or "") for i in db.query(Idea.title, Idea.concept).all()]


def _approaches_offline(item: dict) -> list[dict]:
    styles = [item["visual_style"]] + random.sample([s for s in VISUAL_STYLES if s != item["visual_style"]], 2)
    names = ["Cinematic narrative", "Interactive test-the-viewer", "Fast myth-vs-truth"]
    shapes = [
        "Single continuous story told by the narrator, slow push-ins, one revelation at the end.",
        "Make the viewer experience the effect first, then explain it; ask them to comment their result.",
        "Open on the common belief, break it in 3 beats with kinetic typography, close on the deeper question.",
    ]
    return [{"name": n, "visual_style": s, "structure": sh} for n, s, sh in zip(names, styles, shapes)]


def _from_bank(db: Session, n: int, cycle_id: int, signals: list[TrendSignal]) -> list[Idea]:
    existing = _existing(db)
    pool = [it for it in IDEA_BANK if not is_duplicate(it["title"], it["concept"], existing, 0.8)]
    random.shuffle(pool)
    out = []
    for it in pool[:n]:
        sc = dict(zip(SCORE_DIMENSIONS, it["scores"]))
        out.append(Idea(
            cycle_id=cycle_id, title=it["title"], concept=it["concept"], territory=it["territory"],
            target_audience="Curious 18–34 viewers who enjoy psychology, science and mystery content",
            hook=it["hook"], storyline=f"Hook → set up the everyday experience → reveal: {it['concept']} → payoff.",
            emotional_trigger=it["emotion"], visual_direction=f"{it['visual_style']}; brand look: single motivated light, haze, teal/violet accents.",
            visual_style=it["visual_style"], est_duration_s=it["duration"], payoff=it["payoff"],
            comment_opportunity=it["comment_q"],
            share_reason="Gives viewers a surprising, true thing to test on friends.",
            originality="Topic is known; originality comes from the cinematic treatment, the viewer test and the closing question. Check TikTok search before production to avoid near-duplicates.",
            trend_type="evergreen", scores=sc, opportunity_score=opportunity_score(sc),
            score_notes={"all": "editorial estimate (offline idea bank) — no live demand data"},
            approaches=_approaches_offline(it), generated_by="offline idea bank (curated)",
            fingerprint=fingerprint(it["title"]), status="discovered",
        ))
    return out


IDEA_SYSTEM = """You are the creative director and research lead of a premium TikTok studio.
Brand: {brand}
You generate original short-form video ideas that make people stop scrolling: visually irresistible first frame,
a curiosity gap, progressive reveals, a satisfying or thought-provoking payoff, and an ending that invites comments.
Hard rules:
- Never invent facts, statistics, studies or quotes. If a claim is uncertain or debated, say so in the concept.
- Do not copy existing creators' videos; trend signals are inspiration about curiosity, not templates.
- No misinformation, no fabricated stories presented as fact, no imitation of real people.
- Avoid generic motivational content and slideshow-style ideas.
- Scores are your estimates on a 0-10 scale; 'competition' is how saturated the topic is on TikTok (10 = very saturated).
Return ONLY JSON."""

IDEAS_PER_CALL = 5

IDEA_PROMPT = """Creative territories (starting points, not limits): {territories}

Live trend signals collected today (real data; metric labels say what the number means):
{signals}

Lessons learned from this account's own performance (prioritise these):
{lessons}

Ideas we already have (DO NOT repeat or closely resemble):
{avoid}

Generate {n} fresh ideas. Prefer ideas that are unusual, visually compelling and instantly understandable.
Mix evergreen ideas with ideas that ride a current signal (mark which signal inspired it).
For the {k} strongest ideas include exactly 3 distinct creative approaches.

Return JSON: {{"ideas": [{{
 "title": str, "concept": str, "territory": str, "target_audience": str, "hook": str (first 1-2 seconds, spoken/on-screen),
 "storyline": str, "emotional_trigger": str, "visual_direction": str, "visual_style": one of {styles},
 "est_duration_s": int (15-90), "payoff": str, "comment_opportunity": str, "share_reason": str,
 "originality": str (honest assessment incl. how common the topic already is), "trend_type": "evergreen"|"trending"|"seasonal",
 "inspired_by_signal": str|null,
 "scores": {{"audience_demand":0-10,"novelty":0-10,"hook_potential":0-10,"emotional_impact":0-10,"visual_potential":0-10,"competition":0-10,"shareability":0-10,"production_feasibility":0-10}},
 "approaches": [{{"name": str, "visual_style": str, "structure": str}}] (only for the strongest ideas, else [])
}}]}}"""


def _from_llm(db: Session, n: int, cycle_id: int, signals: list[TrendSignal], confirmed: bool) -> tuple[list[Idea], str]:
    brand = get_setting(db, "brand")
    research = get_setting(db, "research")
    lessons = db.query(StrategyLesson).filter_by(active=True).order_by(StrategyLesson.created_at.desc()).limit(15).all()
    existing = _existing(db)
    sig_lines = "\n".join(
        f"- [{s.source}] {s.title} ({s.metric_label}: {int(s.metric_value) if s.metric_value else 'n/a'})"
        for s in signals[:80]) or "- (no live signals available this cycle)"
    # Each idea is long (17 fields), so ask for a few per call: one large reply runs past the output limit.
    batches = [IDEAS_PER_CALL] * (n // IDEAS_PER_CALL) + ([n % IDEAS_PER_CALL] if n % IDEAS_PER_CALL else [])
    ideas: list[Idea] = []
    model_used = ""
    stopped = ""
    for bsize in batches:
        avoid = "\n".join(f"- {t}" for t, _ in (existing + [(i.title, i.concept) for i in ideas])[-150:]) or "- none yet"
        prompt = IDEA_PROMPT.format(
            territories=", ".join(research["territories"]), signals=sig_lines,
            lessons="\n".join(f"- ({l.category}, {l.confidence}) {l.insight}" for l in lessons) or "- none yet (new account)",
            avoid=avoid, n=bsize, k=max(1, round(bsize / 3)), styles=VISUAL_STYLES)
        try:
            res = llm.complete_json(db, system=IDEA_SYSTEM.format(brand=brand["positioning"]), prompt=prompt,
                                    tier="premium", max_tokens=16000, operation="idea_generation",
                                    confirmed=confirmed, effort="medium")
        except (llm.LLMError, costs.BudgetExceeded, costs.PlanLimit, credits.InsufficientCredits) as e:
            if not ideas:
                raise
            stopped = str(e)  # keep the ideas from the batches that worked
            break
        model_used = res.model
        for raw in (res.data.get("ideas", []) if isinstance(res.data, dict) else res.data):
            title = str(raw.get("title", "")).strip()
            if not title or is_duplicate(title, raw.get("concept", ""), existing + [(i.title, i.concept) for i in ideas]):
                continue
            sc = {d: float((raw.get("scores") or {}).get(d, 5)) for d in SCORE_DIMENSIONS}
            ideas.append(Idea(
                cycle_id=cycle_id, title=title[:300], concept=raw.get("concept", ""), territory=raw.get("territory", ""),
                target_audience=raw.get("target_audience", ""), hook=raw.get("hook", ""), storyline=raw.get("storyline", ""),
                emotional_trigger=raw.get("emotional_trigger", "")[:200], visual_direction=raw.get("visual_direction", ""),
                visual_style=raw.get("visual_style", "")[:100], est_duration_s=int(raw.get("est_duration_s") or 45),
                payoff=raw.get("payoff", ""), comment_opportunity=raw.get("comment_opportunity", ""),
                share_reason=raw.get("share_reason", ""), originality=raw.get("originality", ""),
                trend_type=raw.get("trend_type", "evergreen"),
                source_signals=[raw["inspired_by_signal"]] if raw.get("inspired_by_signal") else None,
                scores=sc, opportunity_score=opportunity_score(sc),
                score_notes={"all": f"AI estimate by {res.model} from live signals; audience_demand is an estimate, not measured TikTok volume"},
                approaches=raw.get("approaches") or None, generated_by=res.model,
                fingerprint=fingerprint(title), status="discovered"))
    return ideas, model_used, stopped


def run_cycle(db: Session, *, confirmed: bool = False, n: int | None = None) -> ResearchCycle:
    n = n or int(get_setting(db, "research").get("ideas_per_cycle", 30))
    cycle = ResearchCycle(status="running")
    db.add(cycle)
    db.commit()
    signals, statuses = trends.collect(db, cycle.id)
    cycle.sources = statuses
    try:
        if llm.available(db):
            ideas, model, stopped = _from_llm(db, n, cycle.id, signals, confirmed)
            cycle.generated_by = model
            if stopped:
                cycle.notes = f"Made {len(ideas)} of {n} ideas, then stopped: {stopped}"
        else:
            ideas = _from_bank(db, n, cycle.id, signals)
            cycle.generated_by = "offline idea bank (curated)"
            if ideas:
                cycle.notes = f"{llm.offline_reason(db)}: ideas came from the curated offline bank (finite). Enable AI generation with a funded ANTHROPIC_API_KEY for live, trend-driven generation."
            else:
                cycle.notes = (f"{llm.offline_reason(db)}. No new ideas: all {len(IDEA_BANK)} curated offline ideas are already in your idea list "
                               "(duplicates are skipped). Trend signals were still collected. Enable AI generation with a funded "
                               "ANTHROPIC_API_KEY for fresh, trend-driven ideas, or add your own with New idea.")
        db.add_all(ideas)
        cycle.idea_count = len(ideas)
        cycle.status = "done"
    except Exception as e:
        cycle.status = "failed"
        cycle.notes = str(e)[:1000]
        db.commit()
        raise
    finally:
        cycle.finished_at = utcnow()
        audit(db, "research.cycle", "research_cycle", cycle.id, {"ideas": cycle.idea_count, "by": cycle.generated_by}, actor="system")
        db.commit()
    return cycle


def generate_approaches(db: Session, idea: Idea, confirmed: bool = False) -> list[dict]:
    if not llm.available(db):
        idea.approaches = _approaches_offline({"visual_style": idea.visual_style or VISUAL_STYLES[0]})
    else:
        res = llm.complete_json(
            db, system=IDEA_SYSTEM.format(brand=get_setting(db, "brand")["positioning"]),
            prompt=(f"Idea: {idea.title}\nConcept: {idea.concept}\nHook: {idea.hook}\n\n"
                    f"Give 3 genuinely different creative approaches (different structure, visual style, emotional angle). "
                    f'Return JSON {{"approaches": [{{"name": str, "visual_style": one of {VISUAL_STYLES}, "structure": str, "hook": str}}]}}'),
            tier="premium", max_tokens=3000, operation="idea_approaches", confirmed=confirmed, idea_id=idea.id)
        idea.approaches = res.data.get("approaches", [])
    db.commit()
    return idea.approaches
