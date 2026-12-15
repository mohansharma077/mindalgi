"""AI Video Clipper module: sources, HLS handling, live highlights, plan gates, admin routes, render options."""
import pytest

from app.modules import all_modules, job_handler
from app.modules.clipping import live, render as R, sources
from app.services import permissions


def test_module_registry_mounts_routes_and_jobs():
    m = all_modules()[0]
    assert m.key == "clipping" and m.name == "AI Video Clipper"
    assert {"clip_ingest", "clip_analyse", "clip_render"} <= set(m.jobs)
    assert job_handler("clip_render") is not None and job_handler("publish") is None
    assert any(r.prefix == "/api/admin/clipping" for r in m.admin_routers)


@pytest.mark.parametrize("url,name", [
    ("https://www.youtube.com/watch?v=x", "YouTube"), ("https://www.twitch.tv/videos/1", "Twitch"),
    ("https://usher.ttvnw.net/x.m3u8", "Twitch"), ("https://www.instagram.com/reel/x", "Instagram"),
    ("https://fb.watch/x", "Facebook"), ("https://vm.tiktok.com/x", "TikTok"),
])
def test_platform_links_get_export_steps(url, name):
    with pytest.raises(sources.SourceError) as e:
        sources.check_public_url(url)
    assert name in str(e.value) and "upload" in str(e.value).lower()


def test_hls_playlists_refuse_encryption_and_report_live():
    assert sources.check_hls_playlist("#EXTM3U\n#EXTINF:6,\na.ts\n")["live"] is True
    assert sources.check_hls_playlist("#EXTM3U\n#EXTINF:6,\na.ts\n#EXT-X-ENDLIST\n")["live"] is False
    for key in ('#EXT-X-KEY:METHOD=AES-128,URI="k"', '#EXT-X-KEY:METHOD=SAMPLE-AES,KEYFORMAT="com.apple.streamingkeydelivery"'):
        with pytest.raises(sources.SourceError, match="encrypted"):
            sources.check_hls_playlist(f"#EXTM3U\n{key}\n#EXTINF:6,\na.ts\n")
    sources.check_hls_playlist("#EXTM3U\n#EXT-X-KEY:METHOD=NONE\n#EXTINF:6,\na.ts\n")
    with pytest.raises(sources.SourceError):
        sources.check_hls_playlist("<html>")


def test_parse_media_playlist():
    pl = live.parse_media('#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXT-X-MEDIA-SEQUENCE:100\n#EXT-X-MAP:URI="init.mp4"\n'
                          '#EXTINF:4.0,\nseg100.m4s\n#EXTINF:3.5,\nhttps://cdn.example.com/seg101.m4s\n',
                          "https://s.example.com/live/index.m3u8")
    assert pl["target"] == 4 and not pl["ended"] and pl["init"] == "https://s.example.com/live/init.mp4"
    assert [(s["seq"], s["dur"]) for s in pl["segments"]] == [(100, 4.0), (101, 3.5)]
    assert pl["segments"][0]["url"] == "https://s.example.com/live/seg100.m4s"


def test_steady_beeps_are_not_highlights_but_a_real_reaction_is():
    beeps = {"hop": 0.1, "z": [0.0] * 600, "bursts": [i * 2.0 for i in range(30)]}
    assert live.markers_for_chunk([], beeps, [], 60.0) == []
    crowd = {"hop": 0.1, "z": [0.0] * 600, "bursts": [31.0]}
    m = live.markers_for_chunk([], crowd, [], 60.0)
    assert len(m) == 1 and m[0]["type"] == "Reaction" and m[0]["t"] == 83.0


def test_output_sizes_and_colours():
    assert R.output_size({"aspect": "9:16"}) == (1080, 1920)
    assert R.output_size({"aspect": "1:1"}) == (1080, 1080)
    assert R.output_size({"aspect": "16:9", "quality": "720p"}) == (1280, 720)
    assert R.ass_colour("#FF8000", "x") == "&H000080FF" and R.ass_colour(None, "d") == "d"
    ass = R.build_clip_ass([{"w": "hello", "s": 0.1, "e": 0.5}], [{"src_a": 0, "src_b": 1, "out_a": 0}],
                           {"caption_style": "pop", "caption_color": "#112233", "caption_font": "Impact", "caption_scale": 1.2},
                           set(), None, 1.0, 1920, 1080)
    assert "PlayResX: 1920" in ass and ",Impact," in ass and "&H00332211" in ass


def test_live_and_logo_are_plan_features():
    assert permissions.route_feature("POST", "/api/clipping/live") == "clipping_live"
    assert permissions.route_feature("POST", "/api/clipping/projects/{pid}/live/stop") == "clipping_live"
    assert permissions.route_feature("POST", "/api/clipping/brand/logo") == "clipping_brand"
    assert permissions.route_feature("GET", "/api/clipping/brand") == "clipping"
    assert "clipping_live" not in permissions.DEFAULT_ENTITLEMENTS["free"]
    assert "clipping_live" in permissions.DEFAULT_ENTITLEMENTS["starter"]


def test_sources_and_admin_api(client):
    src = client.get("/api/clipping/sources").json()
    by = {s["key"]: s for s in src}
    assert by["upload"]["enabled"] and by["hls"]["enabled"] and by["youtube"]["status"] == "export_upload"
    o = client.get("/api/admin/clipping/overview").json()
    assert {"totals", "workspaces", "failed_imports", "failed_exports", "jobs"} <= set(o)
    assert client.get("/api/admin/clipping/jobs").status_code == 200
    s = client.put("/api/admin/clipping/settings", json={"sources": {"hls": False}, "live_segment_s": 90}).json()
    assert s["platform"]["live_segment_s"] == 90 and not s["platform"]["sources"]["hls"]
    assert {x["key"]: x for x in client.get("/api/clipping/sources").json()}["hls"]["enabled"] is False
    assert client.put("/api/admin/clipping/settings", json={"sources": {"youtube": True}}).status_code == 400
    client.put("/api/admin/clipping/settings", json={"sources": {"hls": True}, "live_segment_s": 60})


def test_live_is_refused_on_free_and_validated_on_paid_plans(client):
    body = {"url": "https://www.twitch.tv/somebody", "rights_confirmed": True}
    r = client.post("/api/clipping/live", json=body)  # the test workspace is on Free
    assert r.status_code == 403 and "Live stream clipping" in r.json()["detail"]["message"]
    from app.db import SessionLocal
    from app.models import Plan

    db = SessionLocal()
    free = db.query(Plan).filter_by(code="free").one()
    before = free.entitlements
    free.entitlements = permissions.CORE + ["clipping_live"]
    db.commit()
    try:
        r = client.post("/api/clipping/live", json=body)
        assert r.status_code == 400 and "Twitch" in r.json()["detail"]
        r = client.post("/api/clipping/live", json={"url": "https://example.com/a.m3u8"})
        assert r.status_code == 400 and "authorised" in r.json()["detail"]
    finally:
        free.entitlements = before
        db.commit()
        db.close()


def test_admin_retry_charges_again_and_cancel_refunds(client):
    from app import tenancy
    from app.db import SessionLocal
    from app.models import ClipProject, Job
    from app.services import credits

    db = SessionLocal()
    tenancy.scope(db, 1)
    credits.grant(db, 1, 20, source="admin", kind="admin_grant", description="test", expires_at=None)
    p = ClipProject(title="retry me", source_type="upload", source_path="sources/x.mp4", status="ready", duration_s=60)
    db.add(p)
    db.commit()
    j = Job(kind="clip_analyse", payload={"project_id": p.id, "credits": 2.0}, status="failed", attempts=1,
            last_error="boom")
    db.add(j)
    db.commit()
    before = credits.balance(db)
    assert client.post(f"/api/admin/clipping/jobs/{j.id}/retry").json() == {"ok": True}
    db.expire_all()
    assert credits.balance(db) == before - 2.0
    assert db.get(Job, j.id).status == "queued" and db.get(ClipProject, p.id).status == "analysing"
    assert client.post(f"/api/admin/clipping/jobs/{j.id}/retry").status_code == 409  # only failed jobs
    assert client.post(f"/api/admin/clipping/jobs/{j.id}/cancel").json() == {"ok": True}
    db.expire_all()
    assert credits.balance(db) == before and db.get(Job, j.id).status == "failed"
    assert db.get(ClipProject, p.id).status == "ready"
    db.close()


def test_logo_upload_is_served_only_to_its_workspace(client):
    import cv2
    import numpy as np

    from app.db import SessionLocal
    from app.models import Plan

    db = SessionLocal()
    free = db.query(Plan).filter_by(code="free").one()
    before = free.entitlements
    try:
        png = cv2.imencode(".png", np.full((40, 80, 4), 200, np.uint8))[1].tobytes()
        r = client.post("/api/clipping/brand/logo", files={"file": ("logo.png", png, "image/png")})
        assert r.status_code == 403  # Free plan: logo overlay isn't included
        free.entitlements = permissions.CORE + ["clipping_brand"]
        db.commit()
        r = client.post("/api/clipping/brand/logo", files={"file": ("logo.png", png, "image/png")})
        assert r.status_code == 200, r.text
        url = r.json()["logo_url"]
        assert client.get(url).status_code == 200
        bad = client.post("/api/clipping/brand/logo", files={"file": ("x.png", b"not an image", "image/png")})
        assert bad.status_code == 400
        assert client.delete("/api/clipping/brand/logo").json() == {"logo_url": None}
        assert client.get(url).status_code == 404
    finally:
        free.entitlements = before
        db.commit()
        db.close()
