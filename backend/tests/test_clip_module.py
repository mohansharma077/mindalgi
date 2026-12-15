"""AI Video Clipper module: sources, HLS handling, live highlights, plan gates, admin routes, render options."""
from pathlib import Path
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


def test_downloads_identify_mindalgi_and_accept_ogg():
    """Hosts like Wikimedia refuse anonymous bots (HTTP 403) and serve .ogv as application/ogg."""
    from pathlib import Path
    from app.modules.clipping import service
    assert "https://mindalgi.studio" in sources.USER_AGENT
    assert live.UA["User-Agent"] == sources.USER_AGENT
    assert ".ogv" in sources.VIDEO_EXT
    src = Path(service.__file__).read_text(encoding="utf-8")
    assert '"User-Agent": sources.USER_AGENT' in src and '"application/ogg"' in src


def _sample(path, vcodec, acodec):
    from app.services import media
    media.run_ffmpeg(["-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=12", "-f", "lavfi",
                      "-i", "sine=frequency=440:duration=12", "-c:v", vcodec, "-c:a", acodec, "-shortest", str(path)])
    return path


def test_preview_only_for_formats_browsers_cannot_play(tmp_path):
    from app.modules.clipping import service, signals
    ogv = _sample(tmp_path / "talk.ogv", "libtheora", "libvorbis")
    mp4 = _sample(tmp_path / "talk.mp4", "libx264", "aac")
    info_ogv, info_mp4 = signals.probe(ogv), signals.probe(mp4)
    assert info_ogv["video_codec"] == "theora" and service.needs_preview(ogv, info_ogv)
    assert info_mp4["video_codec"] == "h264" and not service.needs_preview(mp4, info_mp4)
    assert service.needs_preview(tmp_path / "x.mkv", info_mp4)  # MKV isn't reliably playable either
    assert service.needs_preview(tmp_path / "x.mp4", {**info_mp4, "video_codec": "hevc"})


def test_preview_is_playable_mp4_with_same_length(tmp_path):
    from types import SimpleNamespace
    from app.modules.clipping import service, signals
    from app.services import media
    src = _sample(tmp_path / "talk.ogv", "libtheora", "libvorbis")

    class DB:
        def commit(self):
            pass

    proj = SimpleNamespace(source_path=str(src), preview="pending")
    orig_abs, orig_rel = media.abs_path, media.rel
    media.abs_path, media.rel = (lambda p: Path(p)), (lambda p: str(p))
    try:
        service.make_preview(DB(), proj)
    finally:
        media.abs_path, media.rel = orig_abs, orig_rel
    out = Path(proj.preview)
    assert out.name == "talk.preview.mp4" and out.exists()
    info = signals.probe(out)
    assert info["video_codec"] == "h264" and info["audio_codec"] == "aac"
    assert abs(info["duration_s"] - signals.probe(src)["duration_s"]) < 0.3  # same timeline as the original
    assert not list(tmp_path.glob("*.part.mp4"))


def test_preview_failure_leaves_project_usable(tmp_path):
    from types import SimpleNamespace
    from app.modules.clipping import service
    from app.services import media

    class DB:
        def commit(self):
            pass

    bad = tmp_path / "broken.ogv"
    bad.write_bytes(b"not a video")
    proj = SimpleNamespace(source_path=str(bad), preview="pending", status="ready")
    orig = media.abs_path
    media.abs_path = lambda p: Path(p)
    try:
        with pytest.raises(Exception):
            service.make_preview(DB(), proj)
    finally:
        media.abs_path = orig
    assert proj.preview == "failed" and proj.status == "ready"
    assert not list(tmp_path.glob("*.mp4"))


def test_preview_job_never_blocked_by_plan_job_slots():
    """It is queued from inside the import job; on a 1-slot plan counting it would fail the import itself."""
    from app import worker
    assert "clip_preview" in worker.SYSTEM_KINDS
