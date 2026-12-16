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
