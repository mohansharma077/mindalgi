from datetime import timedelta

from app.models import Publication, Video, utcnow


def _pub(client, db, **kw):
    ws = client.get("/api/auth/me").json()["workspace"]["id"]
    v = Video(status="approved", workspace_id=ws)
    db.add(v)
    db.flush()
    p = Publication(video_id=v.id, caption="c", hashtags=[], mode="direct", privacy_level="SELF_ONLY",
                    scheduled_at=utcnow() + timedelta(days=1), workspace_id=ws, **kw)
    db.add(p)
    db.commit()
    return p


def test_post_now_moves_approved_post_to_now(client, db):
    p = _pub(client, db, status="scheduled", approved=True)
    r = client.post(f"/api/publications/{p.id}/post-now")
    assert r.status_code == 200, r.text
    db.refresh(p)
    assert p.status == "scheduled" and p.scheduled_at <= utcnow()


def test_post_now_never_skips_approval(client, db):
    p = _pub(client, db, status="awaiting_approval", approved=False)
    assert client.post(f"/api/publications/{p.id}/post-now").status_code == 400
    db.refresh(p)
    assert p.scheduled_at > utcnow()


def test_clip_posts_get_a_title_in_the_calendar(client, db):
    from app.modules.clipping.models import Clip, ClipProject
    ws = client.get("/api/auth/me").json()["workspace"]["id"]
    proj = ClipProject(title="talk", source_type="upload", workspace_id=ws)
    db.add(proj)
    db.flush()
    clip = Clip(project_id=proj.id, title="Only five years ago", start_s=0, end_s=20, workspace_id=ws)
    db.add(clip)
    db.flush()
    v = Video(status="approved", source="clip", clip_id=clip.id, workspace_id=ws)
    db.add(v)
    db.flush()
    p = Publication(video_id=v.id, caption="a b c d e f g h i j", hashtags=[], mode="direct", privacy_level="SELF_ONLY",
                    status="awaiting_approval", workspace_id=ws)
    bare = Video(status="approved", workspace_id=ws)
    db.add_all([p, bare])
    db.flush()
    q = Publication(video_id=bare.id, caption="a b c d e f g h i j", hashtags=[], mode="manual",
                    privacy_level="SELF_ONLY", status="awaiting_approval", workspace_id=ws)
    db.add(q)
    db.commit()
    titles = {x["id"]: x["title"] for x in client.get("/api/publications").json()}
    assert titles[p.id] == "Only five years ago"
    assert titles[q.id] == "a b c d e f g h…"
