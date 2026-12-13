"""Self-improving strategy loop: analytics -> lessons -> better ideas/scripts."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from ..models import Comment, StrategyLesson
from ..security import audit
from . import analytics, llm
from .app_settings import get_setting

MIN_VIDEOS = 3


def _add(db: Session, category: str, insight: str, evidence: dict, n: int, source: str = "analytics") -> StrategyLesson | None:
    exists = db.query(StrategyLesson).filter_by(insight=insight, active=True).first()
    if exists:
        return None
    conf = "high" if n >= 10 else "medium" if n >= 5 else "low"
    l = StrategyLesson(category=category, insight=insight, evidence=evidence, confidence=conf, sample_size=n, source=source)
    db.add(l)
    return l


def refresh(db: Session, use_ai: bool = False, confirmed: bool = False) -> dict:
    s = analytics.summary(db)
    n = s["with_metrics"]
    created: list[StrategyLesson] = []
    if n < MIN_VIDEOS:
        return {"status": "insufficient_data", "videos_with_metrics": n,
                "note": f"Need at least {MIN_VIDEOS} published videos with metrics before drawing conclusions. Lessons from generic 'viral advice' are deliberately not invented."}
    for dim, cat, label in (("by_territory", "topic", "Topic"), ("by_visual_style", "visual", "Visual style"),
                            ("by_duration", "duration", "Duration"), ("by_edit_style", "structure", "Edit style"),
                            ("by_pacing", "editing", "Shot pacing"), ("by_video_mode", "editing", "Video mode")):
        groups = [g for g in s[dim] if g["videos"] >= 2]
        if len(groups) >= 2:
            top, bottom = groups[0], groups[-1]
            if top["vs_baseline"] and top["vs_baseline"] >= 1.3:
                l = _add(db, cat, f"{label} '{top['key']}' performs {top['vs_baseline']}× your median views ({top['videos']} videos). Make more of it.",
                         {"top": top, "bottom": bottom}, top["videos"])
                created += [l] if l else []
            if bottom["vs_baseline"] and bottom["vs_baseline"] <= 0.7:
                l = _add(db, cat, f"{label} '{bottom['key']}' underperforms ({bottom['vs_baseline']}× median, {bottom['videos']} videos). Rework or deprioritise.",
                         {"bottom": bottom}, bottom["videos"])
                created += [l] if l else []
    for t in s.get("ab_tests", []):
        if t["significant"]:
            l = _add(db, "hook", f"A/B on “{t['title']}”: variant {t['winner']} beat {t['loser']} {t['lift']}× "
                                 f"({t['winner_views']} vs {t['loser_views']} views). Reuse the winning hook pattern.",
                     t, 2)
            created += [l] if l else []
    for r in s["high_performers"][:3]:
        l = _add(db, "hook", f"Outlier: “{r['title']}” hit {r['vs_baseline']}× baseline. Hook: “{r['hook'][:140]}”. Create a follow-up and test a sibling hook.",
                 {"publication_id": r["publication_id"]}, 1)
        created += [l] if l else []
    for r in s["poor_retention"][:3]:
        l = _add(db, "structure", f"“{r['title']}” had {round(100 * r['completion_rate'])}% completion — tighten the middle, move the reveal earlier.",
                 {"publication_id": r["publication_id"]}, 1)
        created += [l] if l else []
    if use_ai and llm.available(db):
        questions = [c.text for c in db.query(Comment).filter(Comment.category == "question").limit(40).all()]
        compact = {k: s[k] for k in ("baseline_median_views", "by_territory", "by_visual_style", "by_duration", "by_edit_style",
                                     "by_hook", "by_pacing", "by_video_mode", "ab_tests")}
        compact["videos"] = [{k: r[k] for k in ("title", "hook", "views", "vs_baseline", "completion_rate", "duration")} for r in s["videos"][:30]]
        res = llm.complete_json(
            db, system="You are a data-driven TikTok content strategist. Only draw conclusions the data supports; state sample sizes; never invent numbers. Return ONLY JSON.",
            prompt=f"Brand: {get_setting(db, 'brand')['positioning']}\nPerformance data: {json.dumps(compact, default=str)[:30000]}\n"
                   f"Audience questions from comments: {questions}\n\n"
                   'Return {"lessons":[{"category":"hook|topic|duration|structure|visual|timing|audience","insight":str,"confidence":"low|medium|high"}],'
                   '"follow_up_ideas":[str], "strategy_summary": str}',
            tier="premium", max_tokens=4000, operation="strategy_synthesis", confirmed=confirmed)
        for it in res.data.get("lessons", []):
            l = _add(db, it.get("category", "topic"), it["insight"], {"model": res.model}, n, source="ai")
            created += [l] if l else []
        if res.data.get("strategy_summary"):
            from .app_settings import update_setting
            update_setting(db, "brand", {"current_strategy": res.data["strategy_summary"],
                                         "follow_up_ideas": res.data.get("follow_up_ideas", [])})
    audit(db, "strategy.refresh", "strategy", None, {"created": len(created)}, actor="system")
    db.commit()
    return {"status": "ok", "created": len(created), "videos_with_metrics": n}
