"""Clipping Studio: moment scoring, cut planning, reframing, credits, link safety, clip videos in publishing."""
import numpy as np
import pytest

from app.models import Clip, ClipProject, CreditEntry, Video
from app.modules.clipping import moments as cm
from app.modules.clipping import render as clip_render, service as clipping
from app.services import credits


def _words(text_lines: list[tuple[str, float]], wps: float = 3.0) -> list[dict]:
    """Synthetic word timings: (sentence, pause after)."""
    out, t = [], 0.0
    for line, pause in text_lines:
        for w in line.split():
            d = 1 / wps
            out.append({"w": w, "s": round(t, 3), "e": round(t + d * 0.85, 3), "p": 0.9})
            t += d
        t += pause
    return out


TALK = [
    ("Okay so um welcome back to the channel, let me just check the mic.", 1.0),
    ("And um before we start thanks to everyone who commented last week.", 1.2),
    ("Why do you forget almost everything you read within a week?", 0.4),
    ("Here's the secret nobody tells you about memory.", 0.4),
    ("Your brain deletes seventy percent of new information within a day.", 0.4),
    ("Forgetting is a feature of the brain, not a bug in your memory.", 0.4),
    ("The brain keeps asking whether it will need this memory again.", 0.4),
    ("Test yourself the next day, then three days later, then a week later.", 0.4),
    ("That's why spaced repetition works for memory, and that's how students remember thousands of facts.", 1.2),
    ("Anyway that's kind of a tangent, I mean, sort of, you know.", 1.5),
    ("And then the other thing which like I mentioned before is related to that.", 1.8),
    ("Uh where was I, right, the update came out on Tuesday I think.", 1.5),
    ("It basically moves a few buttons around in the menu and that's fine I guess.", 2.0),
]


def _energy(n_s: float) -> dict:
    z = list(np.zeros(int(n_s / 0.1) + 10))
    return {"hop": 0.1, "z": z, "db": z, "onsets": [], "silences": []}


def test_moments_prefer_complete_engaging_thoughts():
    words = _words(TALK)
    res = cm.find_moments(words, _energy(words[-1]["e"]), None, [], min_len=12, max_len=45, max_clips=4, min_score=40)
    assert res["clips"], res["notes"]
    best = res["clips"][0]
    assert best["text"].startswith("Why do you forget")  # starts on the hook, not the intro
    assert best["text"].rstrip(".").endswith("thousands of facts")  # ends on the payoff
    # the rambling tangent / outro never becomes a clip
    assert not any(c["text"].startswith(("Anyway", "And then", "Uh where")) for c in res["clips"])
    assert best["reasons"] and best["copy"]["title"]
    assert "memory" in best["keywords"]


def test_unresolved_setup_is_not_a_payoff():
    f = cm._sent_features({"text": "So the trick is simple.", "n": 5, "gap_after": 1.0})
    g = cm._sent_features({"text": "That's why spaced repetition works.", "n": 5, "gap_after": 1.0})
    h = cm._sent_features({"text": "If the answer is no, it throws the memory away.", "n": 10, "gap_after": 0.3})
    assert g["payoff"] > f["payoff"] and g["payoff"] > h["payoff"]


def test_hook_text_drops_boilerplate():
    assert cm._hook_text("Have you ever wondered why time feels faster as you get older?") == "WHY TIME FEELS FASTER AS YOU GET OLDER?"


def _project(db, words, duration=120.0, w=1920, h=1080, vision=None):
    p = ClipProject(title="t", source_type="upload", source_path="sources/x.mp4", duration_s=duration, width=w, height=h,
                    fps=30, has_audio=True, status="analysed", rights_confirmed=True,
                    transcript={"words": words, "sentences": []},
                    signals={"energy": _energy(duration), "vision": vision or {"fps": 2.0, "samples": [], "scene_cuts": []}})
    db.add(p)
    db.flush()
    return p


def test_cut_plan_removes_pauses_and_fillers(db):
    words = _words([("so um this is the first idea", 1.5), ("uh and here is the second idea", 0.2), ("and a third one.", 0.2)])
    p = _project(db, words)
    c = Clip(project_id=p.id, start_s=0.0, end_s=words[-1]["e"], edit=dict(clipping.DEFAULT_EDIT))
    db.add(c)
    db.flush()
    plan = clip_render.plan_segments(p, c)
    assert plan["removed_fillers"] == 2
    assert plan["removed_s"] > 1.0 and plan["jump_cuts"] >= 1
    assert all(w["w"].strip(",") not in ("um", "uh") for w in plan["words"])
    c.edit = {**c.edit, "remove_silence": False, "remove_fillers": False}
    assert clip_render.plan_segments(p, c)["jump_cuts"] == 0


def test_speaker_tracking_has_hysteresis():
    # speaker A on the left talks; a brief detection of B on the right (one sample) must not move the camera
    samples = []
    for i in range(40):
        faces = [[0.3, 0.4, 0.12, 0.03]]
        if i == 20:
            faces = [[0.75, 0.4, 0.2, 0.05]]
        samples.append({"t": i / 2, "m": 0.01, "mcx": None, "f": faces})
    path = clip_render.track_path({"fps": 2.0, "samples": samples, "scene_cuts": []}, 0, 19.5)
    xs = [x for t, x, y in path]
    assert max(xs) < 0.45  # stayed on A
    # if B stays the best choice for several samples, the camera moves over smoothly (no jump)
    for i in range(20, 40):
        samples[i]["f"] = [[0.75, 0.4, 0.2, 0.05]]
    path = clip_render.track_path({"fps": 2.0, "samples": samples, "scene_cuts": []}, 0, 19.5)
    xs = [x for t, x, y in path]
    assert xs[-1] > 0.7 and max(abs(b - a) for a, b in zip(xs, xs[1:])) <= 0.091


def test_reframe_choice(db):
    vis = {"fps": 2.0, "scene_cuts": [], "samples": [{"t": i / 2, "m": 0.0, "mcx": None, "f": [[0.5, 0.4, 0.1, 0.0]]} for i in range(40)]}
    p = _project(db, [], vision=vis)
    assert clip_render.choose_reframe(p, {"reframe": "auto"}, 0, 19) == "track"
    p.signals = {"energy": _energy(20), "vision": {**vis, "samples": [{**s, "f": []} for s in vis["samples"]]}}
    assert clip_render.choose_reframe(p, {"reframe": "auto"}, 0, 19) == "fit"
    p.width, p.height = 1080, 1920
    assert clip_render.choose_reframe(p, {"reframe": "track"}, 0, 19) == "center"  # already vertical


def test_crop_expression_is_flat():
    e = clip_render._pw_linear_expr([(0, 100.0), (0.5, 120.0), (1.0, 120.0), (1.5, 80.0)])
    assert e.startswith("100.0") and "clip(t-0.000,0,0.500)" in e and "(" not in e.split("clip")[0]


def test_credits_charge_refund_and_limit(db):
    from datetime import timedelta
    from app.models import utcnow

    ws = 9001  # a wallet of its own (no subscription logic needed for the ledger rules)
    credits.grant(db, ws, 20, source="pack", kind="pack_purchase", description="test pack",
                  expires_at=utcnow() + timedelta(days=30))
    start = credits.balance(db, ws, cycle=False)
    assert start == 20
    credits.charge(db, 5, "analysis", "test", "clip_project", 1, workspace_id=ws)
    assert credits.balance(db, ws, cycle=False) == 15
    credits.refund(db, 5, "refund", "clip_project", 1, workspace_id=ws)
    assert credits.balance(db, ws, cycle=False) == 20
    with pytest.raises(credits.InsufficientCredits):
        credits.charge(db, 21, "analysis", "too much", "clip_project", 1, workspace_id=ws)
    assert credits.analysis_cost(db, 61) == 2 and credits.render_cost(db, 30) == 2.0
    assert db.query(CreditEntry).filter_by(workspace_id=ws, kind="refund").count() == 1


@pytest.mark.parametrize("url,msg", [
    ("https://www.youtube.com/watch?v=x", "YouTube"), ("https://vm.tiktok.com/abc", "TikTok"),
    ("http://127.0.0.1/a.mp4", "private"), ("ftp://example.com/a.mp4", "http"),
])
def test_link_guard(url, msg):
    with pytest.raises(clipping.ClipError) as e:
        clipping.check_url(url)
    assert msg.lower() in str(e.value).lower()


def test_clip_video_can_be_queued_for_publishing(db, tmp_path):
    from app.services import media, publishing

    p = _project(db, [])
    c = Clip(project_id=p.id, start_s=0, end_s=20, title="A clip", description="desc", hashtags=["#x"])
    db.add(c)
    db.flush()
    f = media.media_root() / "videos" / "clip_test.mp4"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"\x00" * 2048)
    v = Video(source="clip", clip_id=c.id, script_id=None, idea_id=None, path=media.rel(f), status="rendered",
              validation={"ok": True}, ai_generated=False)
    db.add(v)
    db.commit()
    pub = publishing.create(db, v, caption="desc", hashtags=["#x"], scheduled_at=None, mode="manual")
    assert pub.status == "awaiting_approval" and pub.video_id == v.id


def test_api_flow(client, db):
    r = client.get("/api/credits")
    assert r.status_code == 200 and r.json()["balance"] > 0
    r = client.post("/api/clipping/projects/link", json={"url": "https://youtu.be/abc", "rights_confirmed": True})
    assert r.status_code == 400 and "YouTube" in r.json()["detail"]
    r = client.post("/api/clipping/projects/link", json={"url": "https://example.com/a.mp4"})
    assert r.status_code == 400  # rights not confirmed
    assert client.get("/api/clipping/projects").status_code == 200


def test_qa_clip_ends_on_the_answer_not_the_next_guest():
    """Seen on real footage: a Q&A clip ran on into the next student's introduction."""
    lines = [
        ("How much of the Milky Way can you see from the space station?", 0.5),
        ("We can see all of the Milky Way in a single orbit around the Earth.", 0.4),
        ("Right now the Milky Way is in conjunction with the Sun so we cannot see much of it.", 0.4),
        ("But come springtime the Milky Way will be opposite the Sun and we will see all of it.", 0.4),
        ("It is one of the most beautiful sights you can imagine from orbit.", 4.5),
        ("Hi, my name is Lily and I'm in second grade at Hawthorne Elementary.", 0.4),
        ("What spacecraft did you fly to the station on?", 0.4),
        ("I have flown on two different kinds of spacecraft to the station.", 1.0),
    ]
    w = _words(lines)
    end = w[-1]["e"] + 1
    res = cm.find_moments(w, _energy(end), {}, [], min_len=15, max_len=60, max_clips=3, min_score=0)
    top = res["clips"][0]
    assert "Milky Way" in top["text"]
    assert "my name is" not in top["text"].lower()
    assert top["copy"]["hook_text"].startswith("HOW MUCH OF THE MILKY WAY")
