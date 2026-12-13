"""Community module. TikTok's public APIs do not let regular apps read comments, so comments are
imported manually (paste from TikTok). Replies are suggestions only; you post them yourself."""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from ..models import Comment
from . import llm

SPAM_PATTERNS = [r"https?://", r"\bfollow (me|back)\b", r"\bf4f\b", r"\bcheck (my|out my) (page|profile|bio)\b",
                 r"\b(dm|message) me\b", r"\bfree (money|followers|gift)\b", r"(crypto|forex|onlyfans)", r"(.)\1{7,}"]


def heuristic(text: str) -> tuple[str, bool]:
    t = text.lower().strip()
    if any(re.search(p, t) for p in SPAM_PATTERNS):
        return "spam", True
    if "?" in t or re.match(r"^(how|why|what|is|are|can|does|do|where|who|when)\b", t):
        return "question", False
    if re.search(r"\b(you should|make a|do a|part 2|next video|can you do|please do)\b", t):
        return "suggestion", False
    if re.search(r"\b(wrong|fake|false|misleading|not true|cap)\b", t):
        return "criticism", False
    if re.search(r"\b(love|amazing|incredible|best|insane|mind ?blown|wow)\b", t):
        return "praise", False
    return "reaction", False


def import_comments(db: Session, text_block: str, publication_id: int | None) -> list[Comment]:
    out = []
    for line in [l.strip() for l in text_block.splitlines() if l.strip()]:
        author, body = (line.split(":", 1) if ":" in line[:40] else (None, line))
        cat, spam = heuristic(body)
        c = Comment(publication_id=publication_id, author=(author or "").strip() or None, text=body.strip(),
                    category=cat, is_spam=spam)
        db.add(c)
        out.append(c)
    db.commit()
    return out


def analyse(db: Session, comments: list[Comment], confirmed: bool = False) -> dict:
    """Cheap-tier model refines categories, drafts replies, extracts content ideas."""
    if not comments:
        return {"status": "nothing_to_do"}
    if not llm.available(db):
        for c in comments:
            if c.category == "question" and not c.suggested_reply:
                c.suggested_reply = "Great question, thanks for asking! I've noted it for a possible follow-up."
                c.reply_status = "suggested"
            if c.category in ("question", "suggestion"):
                c.content_idea = c.content_idea or f"Follow-up: {c.text[:120]}"
        db.commit()
        return {"status": "ok", "by": f"heuristics ({llm.offline_reason(db)})"}
    payload = [{"id": c.id, "text": c.text[:400]} for c in comments[:60]]
    res = llm.complete_json(
        db, system="You manage a creator's TikTok community. Replies must be warm, specific, honest, short (<150 chars), never argumentative, never claim facts you can't support. Return ONLY JSON.",
        prompt=f"Comments: {payload}\nFor each return category (question|suggestion|praise|criticism|reaction|spam), "
               'is_spam, a suggested reply (or null for spam), and a content_idea if it suggests a follow-up video.\n'
               'Return {"items":[{"id":int,"category":str,"is_spam":bool,"suggested_reply":str|null,"content_idea":str|null}]}',
        tier="cheap", max_tokens=6000, operation="comment_triage", confirmed=confirmed)
    by_id = {c.id: c for c in comments}
    for it in res.data.get("items", []):
        c = by_id.get(it.get("id"))
        if not c:
            continue
        c.category = it.get("category", c.category)
        c.is_spam = bool(it.get("is_spam", c.is_spam))
        c.suggested_reply = it.get("suggested_reply")
        c.content_idea = it.get("content_idea")
        c.reply_status = "suggested" if c.suggested_reply else "none"
    db.commit()
    return {"status": "ok", "by": res.model}
