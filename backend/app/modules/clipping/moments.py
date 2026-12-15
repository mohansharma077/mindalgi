"""Find genuinely engaging moments in a long video and turn them into clip candidates.

A candidate is always a *complete thought*: it starts on a sentence that works as an opener and ends
on a sentence boundary, ideally a payoff. Every window between min_len and max_len is scored on
transparent, explainable signals; the best non-overlapping windows above a quality bar are kept.
If the footage has few strong moments we return few clips rather than padding with random segments.

Signals (all computed from the footage itself):
  hook       first sentence: questions, curiosity gaps, bold claims, numbers, "you", punchy length
  payoff     last sentence: conclusions, punchlines, reactions after it, a natural pause
  energy     loudness relative to this speaker's own baseline + dynamics
  reaction   laughter/applause markers, loudness onsets, exclamations, emotional language
  substance  on-topic keywords, numbers, low filler, one clear focus
  pace       words per second and dead-air ratio
  structure  question -> answer, story markers, no dangling opener
  visual     speaker on screen, motion / scene changes (for b-roll heavy footage)
"""
from __future__ import annotations

import math
import re
from collections import Counter

import numpy as np

STOP = set("""a an the and or but so if then than that this these those to of in on at by for with from up down out
over under is are was were be been being am do does did have has had i you he she it we they me him her us them my
your his its our their mine yours what which who whom whose when where why how all any both each few more most other
some such no nor not only own same too very can will just don should now also into about as because while until
again further once here there s t re ve ll d m im it's i'm you're that's don't can't won't didn't isn't wasn't
gonna wanna yeah yes okay ok oh like really actually basically literally know think going get got thing things
lot kind sort mean right well um uh one two would could say said see go make made way much even back still something
people want need let us really little look within week weeks day days year years time times later
first last next new old good great bad big small long short high low part place point case fact number
another every many much few less least lot lots maybe perhaps probably anyway though although however
still yet already ever never always often sometimes today tomorrow yesterday tonight around across
thing stuff someone something anyone anything everyone everything nobody nothing somebody whatever
said says saying told tell tells come comes came coming take takes took taking give gives gave giving
use used using find found keep kept put puts call called try tried feel feels felt seem seems seemed
start started end ended talk talking talked mentioned related actually tangent wondered wonder
okay yeah right sure guess bit pretty quite enough else ones almost before after three four five six seven
eight nine ten hundred thousand answer question bring become wanted doing going getting makes making""".split())

FILLERS = {"um", "uh", "erm", "er", "ah", "hmm", "mm", "uhm"}
SOFT_FILLERS = ("you know", "i mean", "sort of", "kind of", "basically", "literally")

HOOK_PATTERNS = [
    (r"\b(did you know|have you ever|what if|why (do|does|did|is|are)|how (do|does|did|to)|what happens)\b", 0.35, "asks the viewer a question"),
    (r"\b(the (secret|truth|reason|problem|mistake|trick|key) (is|was|to|about|behind)|here'?s (why|what|how|the thing)|"
     r"nobody (tells|talks|knows)|most people (don'?t|never|think)|no one (tells|talks|knows))\b", 0.4, "opens a curiosity gap"),
    (r"\b(i was wrong|i (quit|lost|failed|got fired|almost)|changed my life|the worst|the best|biggest mistake|"
     r"never (do|again)|stop (doing|using)|you'?re doing it wrong)\b", 0.35, "makes a bold, personal claim"),
    (r"\b(imagine|picture this|listen|let me tell you|here'?s a story|true story|so this happened)\b", 0.3, "pulls the viewer into a story"),
    (r"\b(this is (crazy|insane|wild|unbelievable)|you won'?t believe|blew my mind|shocking)\b", 0.3, "signals a surprise"),
]
PAYOFF_PATTERNS = re.compile(
    r"\b(that'?s (why|how|what|the (point|key|secret|lesson))|(?<!if )the (answer|lesson|point|takeaway) is|which means|"
    r"in the end|bottom line|and it worked|that changed everything|so (remember|next time)|turns out|"
    r"and that'?s (it|how|why)|so the (answer|lesson) is)\b", re.I)
# endings that open something the clip never resolves (a set-up, a list intro, a promise)
UNRESOLVED = re.compile(r"(:$|\b(is|was) (simple|easy|this)\.?$|\bhere'?s (how|why|what)\b|\b(first|step one|number one)[,.]?$|"
                        r"\blet me (explain|show)|\bthe (trick|secret|key|reason) is\.?$|\b(two|three|four|five) (things|reasons|ways)\b)", re.I)
STORY = re.compile(r"\b(one day|when i was|i remember|the first time|story|years ago|last (week|year|night)|"
                   r"so i (was|went|said|called)|suddenly|out of nowhere)\b", re.I)
EMOTION = re.compile(r"\b(amazing|crazy|insane|love|hate|scared|terrified|shocked|incredible|unbelievable|hilarious|"
                     r"funny|wow|oh my god|holy|wild|painful|cried|angry|furious|obsessed|brutal|beautiful|"
                     r"disgusting|terrible|awesome|genius|ridiculous|nightmare|dream)\b", re.I)
BAD_OPENER = re.compile(r"^(and|but|so|or|because|um|uh|yeah|yes|no|okay|ok|right|like|which|also|plus|then|anyway|anyways|"
                        r"alright|where was i|as i said|like i said|i mean)\b", re.I)
BACKREF_OPENER = re.compile(r"^(he|she|they|it|that|this|those|these|him|her|them)\b(?! (is|was) (the|a|why|how))", re.I)
# Logistics and hand-overs: never the end of a clip, and they dilute a clip's substance.
TRANSITION = re.compile(r"^(hi|hello|hey)\b|\bmy name is\b|^(in|from) (the )?[\w-]+ grade\b|\bi'?m (a|an|in) [\w -]{0,20}(grade|grader|student|year)\b|\b(next|our next|the next) (question|guest|topic)\b|"
                        r"\bover to you\b|\bback to you\b|\bplease (stand by|welcome)\b|^thank(s| you)\b", re.I)
BOILERPLATE = re.compile(r"\b(can|how do) you hear me\b|\bloud and clear\b|\bstand by\b|\bopening remarks\b|"
                         r"\bwelcome (back )?to\b|\bthanks? (you )?(for|so much for) (having|joining|watching|listening|tuning)\b|"
                         r"\b(like and )?subscribe\b|\bsponsored by\b|\btoday'?s sponsor\b|\bcheck the mic\b|\bshare my screen\b|"
                         r"\bbefore we (start|begin|get started)\b|\blet'?s get started\b|\bhousekeeping\b|\bdownlink\b|"
                         r"\bgood (morning|afternoon|evening)\b|\bi'?d like to (thank|welcome|introduce)\b|\b(special|big) thanks\b|"
                         r"\bmade this (possible|happen)\b|\bit'?s (my|an|a great) (honou?r|pleasure|privilege)\b", re.I)
NUMBER = re.compile(r"\b(\d[\d,.]*\s*(%|percent|x|times|years?|months?|days?|hours?|minutes?|dollars?|k|million|billion)?|"
                    r"(one|two|three|five|ten|hundred|thousand|million|billion) (percent|times|years|dollars))\b", re.I)


def _norm_word(w: str) -> str:
    return re.sub(r"[^a-z0-9']", "", w.lower())


# ---------------------------------------------------------------- sentences
def sentences(words: list[dict], max_words: int = 45) -> list[dict]:
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        gap = (nxt["s"] - w["e"]) if nxt else 9.0
        end_punct = bool(re.search(r"[.!?]['\"]?$", w["w"]))
        cap_next = bool(nxt and nxt["w"][:1].isupper() and nxt["w"].strip(".,?!") not in ("I", "I'm", "I've", "I'll", "I'd"))
        if end_punct or gap > 0.7 or (cap_next and gap >= 0.22) or len(cur) >= max_words or nxt is None:
            out.append(_sentence(cur, gap))
            cur = []
    return out


def _sentence(ws: list[dict], gap_after: float) -> dict:
    text = " ".join(w["w"] for w in ws)
    return {"s": ws[0]["s"], "e": ws[-1]["e"], "text": text, "n": len(ws), "gap_after": round(min(gap_after, 9.0), 2),
            "i0": None}


def _sent_features(s: dict) -> dict:
    t = s["text"]
    low = t.lower()
    hook, hook_why = 0.0, []
    for pat, w, why in HOOK_PATTERNS:
        if re.search(pat, low):
            hook += w
            hook_why.append(why)
    if t.rstrip().endswith("?"):
        hook += 0.25
        if "asks the viewer a question" not in hook_why:
            hook_why.append("opens with a question")
    if NUMBER.search(low):
        hook += 0.12
    if re.search(r"\byou\b|\byour\b", low):
        hook += 0.08
    if re.search(r"\b(best|worst|biggest|most|only|always|never|every|nobody|everyone)\b", low):
        hook += 0.08
    if 4 <= s["n"] <= 18:
        hook += 0.1
    elif s["n"] > 35:
        hook -= 0.15
    dangling = bool(BAD_OPENER.search(t)) or bool(BACKREF_OPENER.search(t)) or t[:1].islower()
    if dangling:
        hook -= 0.3
    payoff = 0.0
    if PAYOFF_PATTERNS.search(low):
        payoff += 0.45
    if t.rstrip().endswith("!"):
        payoff += 0.15
    if s["gap_after"] >= 0.7:
        payoff += 0.2
    if t.rstrip().endswith((".", "!")):
        payoff += 0.1
    if t.rstrip().endswith("?"):
        payoff += 0.08  # cliffhanger endings are allowed but weaker than a resolution
    if UNRESOLVED.search(t.strip()):
        payoff -= 0.45
    transition = bool(TRANSITION.search(t))
    boiler = bool(BOILERPLATE.search(low))
    if transition:
        payoff = 0.0
    toks = [_norm_word(x) for x in t.split()]
    fill = sum(1 for x in toks if x in FILLERS) + sum(low.count(f) for f in SOFT_FILLERS)
    return {"hook": max(0.0, min(1.0, hook)), "hook_why": hook_why, "payoff": max(0.0, min(1.0, payoff)), "dangling": dangling,
            "question": t.rstrip().endswith("?"), "exclaim": t.count("!"), "emotion": len(EMOTION.findall(low)),
            "story": bool(STORY.search(low)), "numbers": len(NUMBER.findall(low)), "filler": fill,
            "transition": transition, "boiler": boiler,
            "tokens": [x for x in toks if x and x not in STOP and len(x) > 2 and not x.isdigit()]}


def global_keywords(sents: list[dict], k: int = 25) -> list[str]:
    df, tf = Counter(), Counter()
    for s in sents:
        if s["f"].get("transition") or s["f"].get("boiler"):
            continue
        toks = s["f"]["tokens"]
        tf.update(toks)
        df.update(set(toks))
    n = max(1, len(sents))
    scored = {w: c * math.log(1 + n / df[w]) for w, c in tf.items() if c >= 2}
    return [w for w, _ in sorted(scored.items(), key=lambda x: -x[1])[:k]]


# ---------------------------------------------------------------- helpers over signals
def _energy_slice(energy: dict, a: float, b: float) -> np.ndarray:
    z = energy.get("z") or []
    if not z:
        return np.zeros(1)
    hop = energy["hop"]
    i0, i1 = int(a / hop), max(int(a / hop) + 1, int(b / hop))
    return np.asarray(z[i0:i1] or [0.0], dtype=float)


def _visual_slice(vis: dict | None, a: float, b: float) -> list[dict]:
    if not vis or not vis.get("samples"):
        return []
    fps = vis.get("fps", 2.0)
    return vis["samples"][max(0, int(a * fps)): int(b * fps) + 1]


def _sig(x: float, mid: float, scale: float) -> float:
    return 1 / (1 + math.exp(-(x - mid) / scale))


def fmt_t(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


# ---------------------------------------------------------------- window scoring
WEIGHTS = {"hook": 0.24, "payoff": 0.11, "energy": 0.12, "reaction": 0.11, "substance": 0.13, "pace": 0.09,
           "structure": 0.12, "visual": 0.04, "length": 0.04}


def score_window(sents: list[dict], i: int, j: int, energy: dict, vis: dict | None, events: list[dict],
                 keywords: set[str], ideal: float) -> dict:
    win = sents[i:j + 1]
    a, b = win[0]["s"], win[-1]["e"]
    dur = b - a
    first = win[0]["f"]
    last = win[-1]["f"]
    # hook: first sentence (and a strong second line if the first is a short setup), plus opening energy
    hook_txt = first["hook"]
    if len(win) > 1 and win[0]["n"] <= 8:
        hook_txt = max(hook_txt, 0.75 * win[1]["f"]["hook"] + 0.25 * first["hook"])
    open_e = float(np.mean(_energy_slice(energy, a, a + 3)))
    hook = 0.8 * hook_txt + 0.2 * _sig(open_e, 0.3, 0.6)
    if first["dangling"]:
        hook *= 0.55
    # payoff: last sentence + a reaction right after it
    react_after = any(b - 0.3 <= ev["t"] <= b + 3 for ev in events) or any(b - 0.5 <= t <= b + 2.5 for t in energy.get("onsets", []))
    payoff = min(1.0, last["payoff"] + (0.25 if react_after else 0))
    # energy: level relative to this speaker + dynamics
    e = _energy_slice(energy, a, b)
    energy_s = 0.65 * _sig(float(np.mean(e)), 0.15, 0.45) + 0.35 * _sig(float(np.std(e)), 0.9, 0.35)
    # reactions inside the window
    n_onsets = sum(1 for t in energy.get("onsets", []) if a + 1 < t < b)
    n_events = sum(1 for ev in events if a <= ev["t"] <= b)
    exclaim = sum(s["f"]["exclaim"] for s in win)
    emo = sum(s["f"]["emotion"] for s in win)
    reaction = min(1.0, 0.22 * n_events + 0.12 * n_onsets * 30 / max(dur, 1) + 0.08 * exclaim + 0.07 * emo)
    # substance: on-topic words, numbers, one clear focus, little filler
    toks = [t for s in win for t in s["f"]["tokens"]]
    n_words = sum(s["n"] for s in win)
    on_topic = sum(1 for t in toks if t in keywords) / max(1, len(toks))
    focus = Counter(toks).most_common(1)[0][1] if toks else 0
    numbers = sum(s["f"]["numbers"] for s in win)
    filler_ratio = sum(s["f"]["filler"] for s in win) / max(1, n_words)
    substance = (0.4 * min(1.0, on_topic / 0.25) + 0.25 * min(1.0, focus / 4) + 0.2 * min(1.0, numbers / 2)
                 + 0.15 * min(1.0, len(set(toks)) / max(1, n_words) / 0.35)) * (1 - min(0.6, filler_ratio * 6))
    # pace: words per second and dead air
    speech = sum(s["e"] - s["s"] for s in win)
    wps = n_words / max(speech, 0.1)
    dead = max(0.0, 1 - speech / max(dur, 0.1))
    pace = (1 - min(1.0, abs(wps - 3.0) / 1.6)) * (1 - min(1.0, max(0.0, dead - 0.12) * 2.2))
    # structure: question -> answer, story, complete start/end
    q_early = any(s["f"]["question"] and s["n"] >= 5 and s["f"]["hook"] >= 0.3 for s in win[: max(1, len(win) // 3)])
    answered = q_early and not win[-1]["f"]["question"]
    story = sum(1 for s in win if s["f"]["story"])
    structure = min(1.0, (0.4 if answered else 0) + 0.15 * min(story, 2) + (0.25 if not first["dangling"] else 0)
                    + (0.2 if last["payoff"] >= 0.3 else 0.05))
    # visual: speaker on screen; for b-roll heavy footage, motion and cut rhythm
    vs = _visual_slice(vis, a, b)
    if vs:
        face = sum(1 for s in vs if s["f"]) / len(vs)
        motion = float(np.mean([s["m"] for s in vs]))
        cuts = sum(1 for t in (vis or {}).get("scene_cuts", []) if a < t < b)
        visual = 0.5 * face + 0.3 * _sig(motion, 0.02, 0.01) + 0.2 * min(1.0, cuts / max(1, dur / 6))
    else:
        visual = 0.4
    length = 1 - min(1.0, abs(dur - ideal) / max(ideal, 1))
    boiler_ratio = sum(1 for s in win if s["f"]["boiler"]) / len(win)
    tail = win[max(1, int(len(win) * 0.6)):]
    spill = any(s["f"]["transition"] for s in tail) or (answered and any(
        s["f"]["question"] and s["n"] >= 5 for s in tail))
    if spill:
        structure *= 0.5
    qs = [k for k, s in enumerate(win) if s["f"]["question"] and s["n"] >= 5 and k > 0]
    topic_switch = False
    if qs:
        before = {t for s in win[:qs[0]] for t in s["f"]["tokens"]}
        after = {t for s in win[qs[0]:] for t in s["f"]["tokens"]}
        topic_switch = len(before & after) / max(1, min(len(before), len(after))) < 0.15
        if topic_switch:
            structure *= 0.6
    parts = {"hook": hook, "payoff": payoff, "energy": energy_s, "reaction": reaction, "substance": substance,
             "pace": pace, "structure": structure, "visual": visual, "length": length}
    total = (sum(WEIGHTS[k] * v for k, v in parts.items()) * (1 - 0.7 * boiler_ratio) * (0.85 if spill else 1.0)
             * (0.88 if topic_switch else 1.0))
    # Calibrate to 0-100: a window has to be strong on several axes to reach the 70s.
    score = round(100 * min(1.0, total / 0.8), 1)
    return {"start": a, "end": b, "dur": dur, "score": score, "parts": {k: round(v, 3) for k, v in parts.items()},
            "detail": {"wps": round(wps, 2), "dead_air": round(dead, 2), "onsets": n_onsets, "events": n_events,
                       "exclaim": exclaim, "emotion": emo, "numbers": numbers, "filler_ratio": round(filler_ratio, 3),
                       "answered_question": answered, "story": story, "react_after": react_after,
                       "boilerplate": round(boiler_ratio, 2), "runs_into_next_topic": spill, "topic_switch": topic_switch,
                       "focus_word": Counter(toks).most_common(1)[0][0] if toks else None, "focus_count": focus}}


def reasons_for(c: dict, sents: list[dict]) -> list[str]:
    p, d = c["parts"], c["detail"]
    first = sents[c["i"]]
    out = []
    if p["hook"] >= 0.45:
        why = first["f"]["hook_why"][0] if first["f"]["hook_why"] else "strong first line"
        out.append(f"Hook {why}: “{first['text'][:90]}”")
    if d["answered_question"]:
        out.append("Poses a question and answers it inside the clip")
    if d["story"]:
        out.append("Tells a story (narrative markers)")
    if d["events"] or d["onsets"] >= 2:
        bits = []
        if d["events"]:
            bits.append(f"{d['events']} laughter/applause marker(s)")
        if d["onsets"]:
            bits.append(f"{d['onsets']} loudness spike(s)")
        out.append("Audience/speaker reactions: " + ", ".join(bits))
    if p["energy"] >= 0.6:
        out.append("Higher energy than the speaker's average")
    if p["payoff"] >= 0.45:
        last = sents[c["j"]]
        out.append(f"Ends on a payoff: “{last['text'][-80:]}”")
    if d["focus_word"] and d["focus_count"] >= 3:
        out.append(f"Stays on one topic (“{d['focus_word']}” ×{d['focus_count']})")
    if d["numbers"]:
        out.append(f"Concrete details ({d['numbers']} number(s)/stat(s))")
    if p["pace"] >= 0.7:
        out.append(f"Tight pacing: {d['wps']} words/s, {int(d['dead_air'] * 100)}% dead air")
    if d["filler_ratio"] > 0.04:
        out.append(f"Note: some filler words ({int(d['filler_ratio'] * 100)}% of words) — filler removal helps")
    if first["f"]["dangling"]:
        out.append("Note: opener refers back to earlier context; consider trimming the start")
    return out[:7]


def moment_type(c: dict) -> str:
    p, d = c["parts"], c["detail"]
    if d["answered_question"]:
        return "Q&A"
    cands = {"Hook": p["hook"] * 1.1, "Reaction": p["reaction"] * 1.15, "Story": 0.5 * min(d["story"], 2) / 2 + 0.3 * p["structure"],
             "Insight": 0.5 * p["substance"] + 0.5 * p["payoff"], "Highlight": 0.6 * p["energy"] + 0.4 * p["visual"]}
    return max(cands, key=cands.get)


# ---------------------------------------------------------------- selection
def _overlap(a: dict, b: dict) -> float:
    inter = max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))
    return inter / max(0.1, min(a["dur"], b["dur"]))


def find_moments(words: list[dict], energy: dict, vis: dict | None, events: list[dict], *, min_len: float = 20,
                 max_len: float = 60, max_clips: int = 8, min_score: float = 45) -> dict:
    sents = sentences(words)
    for k, s in enumerate(sents):
        s["idx"] = k
        s["f"] = _sent_features(s)
    keywords = global_keywords(sents)
    kw = set(keywords)
    ideal = min(max_len, max(min_len, 34.0))
    cands = []
    for i in range(len(sents)):
        if sents[i]["f"]["dangling"] and sents[i]["f"]["hook"] < 0.2:
            continue  # never start a clip mid-thought unless the line is itself a strong hook
        if sents[i]["f"]["boiler"] or (sents[i]["f"]["transition"] and sents[i]["f"]["hook"] < 0.3):
            continue
        for j in range(i, len(sents)):
            dur = sents[j]["e"] - sents[i]["s"]
            if dur > max_len:
                break
            if j > i and sents[j]["s"] - sents[j - 1]["e"] >= 3.5 and not sents[j - 1]["f"]["question"]:
                break  # a long dead-air gap is a segment boundary (next guest, next question, a break)
            if dur < min_len or sents[j]["f"]["transition"]:
                continue
            c = score_window(sents, i, j, energy, vis, events, kw, ideal)
            c["i"], c["j"] = i, j
            cands.append(c)
    cands.sort(key=lambda c: -c["score"])
    picked: list[dict] = []
    for c in cands:
        if len(picked) >= max_clips:
            break
        if c["score"] < min_score:
            break
        if all(_overlap(c, p) <= 0.25 for p in picked):
            picked.append(c)
    scores = [c["score"] for c in cands]
    for c in picked:
        c["reasons"] = reasons_for(c, sents)
        c["type"] = moment_type(c)
        c["text"] = " ".join(s["text"] for s in sents[c["i"]:c["j"] + 1])
        c["percentile"] = round(100 * sum(1 for s in scores if s <= c["score"]) / max(1, len(scores)), 1)
        cnt = Counter(t for s in sents[c["i"]:c["j"] + 1] for t in s["f"]["tokens"] if t in kw or len(t) > 6)
        c["keywords"] = [w for w, _ in sorted(cnt.items(), key=lambda x: (x[0] not in kw, -x[1]))[:6]]
        c["copy"] = rule_copy(c, sents)
    notes = []
    if not sents:
        notes.append("No speech detected, so moments were chosen from audio energy and visual activity only.")
    elif len(picked) < max_clips:
        best = cands[0]["score"] if cands else 0
        notes.append(f"Only {len(picked)} moment(s) cleared the quality bar ({min_score:g}/100); best window scored "
                     f"{best:g}. Fewer, better clips beats padding with weak segments; lower the bar in settings to see more.")
    return {"clips": picked, "keywords": keywords, "sentence_count": len(sents), "window_count": len(cands),
            "notes": notes, "sentences": [{"s": s["s"], "e": s["e"], "text": s["text"]} for s in sents]}


def find_moments_visual(energy: dict, vis: dict | None, duration: float, *, min_len: float, max_len: float,
                        max_clips: int, min_score: float) -> dict:
    """Fallback for footage without speech (gameplay, sport, music): loud + busy + visually varied windows."""
    L = min(max_len, max(min_len, 25.0))
    cuts = (vis or {}).get("scene_cuts", [])
    cands = []
    t = 0.0
    while t + L <= duration:
        a = t
        b = t + L
        e = _energy_slice(energy, a, b)
        vs = _visual_slice(vis, a, b)
        motion = float(np.mean([s["m"] for s in vs])) if vs else 0
        n_cuts = sum(1 for c in cuts if a < c < b)
        onsets = sum(1 for o in energy.get("onsets", []) if a < o < b)
        parts = {"energy": _sig(float(np.mean(e)), 0.2, 0.5), "peaks": min(1.0, onsets / 3),
                 "motion": _sig(motion, 0.025, 0.012), "variety": min(1.0, n_cuts / max(1, L / 5))}
        score = round(100 * (0.35 * parts["energy"] + 0.25 * parts["peaks"] + 0.25 * parts["motion"] + 0.15 * parts["variety"]), 1)
        cands.append({"start": a, "end": b, "dur": L, "score": score, "parts": parts,
                      "detail": {"onsets": onsets, "cuts": n_cuts}})
        t += 2.0
    cands.sort(key=lambda c: -c["score"])
    picked = []
    for c in cands:
        if len(picked) >= max_clips or c["score"] < min_score:
            break
        if all(_overlap(c, p) <= 0.2 for p in picked):
            # snap the start to a nearby scene cut so the clip opens on a fresh shot
            near = [x for x in cuts if c["start"] - 1.5 <= x <= c["start"] + 1.5]
            if near:
                c["start"] = near[0]
                c["end"] = c["start"] + c["dur"]
            c["reasons"] = [f"{c['detail']['onsets']} loudness spike(s)", f"{c['detail']['cuts']} scene change(s)",
                            "Audio-visual analysis only (no speech found)"]
            c["type"] = "Highlight"
            c["text"] = ""
            c["keywords"] = []
            c["percentile"] = None
            c["copy"] = {"title": f"Highlight at {fmt_t(c['start'])}", "hook_text": "", "description": "", "hashtags": []}
            picked.append(c)
    return {"clips": picked, "keywords": [], "sentence_count": 0, "window_count": len(cands), "sentences": [],
            "notes": ["No usable speech was found, so clips were picked from loudness peaks, motion and scene changes. "
                      "Titles and captions will need your input."]}


# ---------------------------------------------------------------- copy (offline rules)
def _shorten(text: str, max_words: int) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    clause = re.split(r"(?<=[,;:—-])\s|\s(?:and|but|because)\s", text)[0]
    words = (clause if 3 <= len(clause.split()) <= max_words else text).split()
    out = " ".join(words[:max_words]).rstrip(",;:—- ")
    return out


LEAD_IN = re.compile(r"^(so|okay|ok|well|and|but|now|right|alright|have you ever (wondered|noticed|thought about)|"
                     r"did you know( that)?|here'?s|let me tell you|i want to (tell|show) you|the thing is|"
                     r"i was wondering( if)?|i wanted to ask( you)?|(and )?my (first |next )?question (for|to) (you|you guys|y'?all) is|"
                     r"(and )?my question is|can you tell (me|us))[,:]?\s+", re.I)
TRAILING = set("""a an the of to in on at for with from by and or but so is are was were be been can could will would
do does did you your i we they it its that this these those have has had when while if as about than then just really
very like my our their his her me us them what which who how why where there here not no""".split())


def _hook_text(text: str, max_words: int = 8) -> str:
    t = re.sub(r"\s+", " ", text).strip()
    for _ in range(2):
        t = LEAD_IN.sub("", t)
    words = t.split()
    if len(words) > max_words:
        full = words
        words = words[:max_words]
        while len(words) < len(full) and len(words) < max_words + 2 and full[len(words)][:1].isupper():
            words.append(full[len(words)])  # keep "Milky Way", "New York" together
        while len(words) > 3 and _norm_word(words[-1]) in TRAILING and not words[-1][:1].isupper():
            words.pop()
    out = " ".join(words).rstrip(",;:—- ")
    q = text.rstrip().endswith("?") and len(t.split()) <= max_words
    return (out.rstrip(".?!") + ("?" if q else "")).upper()


def rule_copy(c: dict, sents: list[dict]) -> dict:
    """Title, on-screen hook, description and hashtags built only from what is said in the clip."""
    win = [s for s in sents if c["start"] - 0.05 <= s["s"] and s["e"] <= c["end"] + 0.05]
    if not win:
        return {"title": "Highlight", "hook_text": "", "description": "", "hashtags": []}
    best = max(win[: max(1, min(3, len(win)))], key=lambda s: s["f"]["hook"] if "f" in s else 0)
    q = next((s for s in win if s["text"].rstrip().endswith("?")), None)
    title_src = q["text"] if q and (q["s"] - c["start"]) < 12 else best["text"]
    stripped = LEAD_IN.sub("", re.sub(r"\s+", " ", title_src).strip())
    title = _shorten(stripped or title_src, 12)
    if title_src.rstrip().endswith("?") and not title.endswith("?") and len(stripped.split()) <= 12:
        title = title.rstrip(".") + "?"
    if len(title) > 80:
        title = title[:77].rsplit(" ", 1)[0] + "…"
    hook = _hook_text(best["text"])
    desc = " ".join(s["text"] for s in win[:2])
    if len(desc) > 150:
        desc = desc[:147].rsplit(" ", 1)[0] + "…"
    tags = ["#" + re.sub(r"[^a-z0-9]", "", k) for k in (c.get("keywords") or [])[:4] if len(k) > 3]
    return {"title": title[0].upper() + title[1:] if title else "Highlight", "hook_text": hook,
            "description": desc, "hashtags": list(dict.fromkeys(tags))}
