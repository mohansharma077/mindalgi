"""Resumable chunked uploads (large files through Cloudflare) and pasted platform links."""
from __future__ import annotations

import httpx

from app.modules.clipping import router as clip_router, sources
from app.services import media
from test_billing import signup


def _video(path):
    media.run_ffmpeg(["-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=12", "-f", "lavfi",
                      "-i", "sine=frequency=440:duration=12", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(path)])
    return path.read_bytes()


def test_upload_in_chunks_resumes_after_a_dropped_chunk(client, tmp_path, monkeypatch):
    monkeypatch.setattr(clip_router, "CHUNK", 64 * 1024)
    data = _video(tmp_path / "talk.mp4")
    c = signup("chunks@example.test")
    r = c.post("/api/clipping/uploads", json={"filename": "talk.mp4", "size": len(data), "rights_confirmed": True})
    assert r.status_code == 200, r.text
    uid, size = r.json()["upload_id"], 64 * 1024
    assert c.put(f"/api/clipping/uploads/{uid}?offset=0", content=data[:size]).json()["received"] == size
    # the browser lost its place and resends the first chunk: the server says where it really is
    again = c.put(f"/api/clipping/uploads/{uid}?offset=0", content=data[:size]).json()
    assert again == {"received": size, "size": len(data), "resync": True}
    assert c.post(f"/api/clipping/uploads/{uid}/complete").status_code == 409  # not finished yet
    assert c.get(f"/api/clipping/uploads/{uid}").json()["received"] == size  # what a reloaded page asks
    off = size
    while off < len(data):
        off = c.put(f"/api/clipping/uploads/{uid}?offset={off}", content=data[off:off + size]).json()["received"]
    p = c.post(f"/api/clipping/uploads/{uid}/complete").json()
    assert p["status"] in ("ready", "ingesting") and p["title"] == "talk" and round(p["duration_s"]) == 12


def test_uploads_need_rights_a_video_name_and_stay_in_their_workspace(client):
    a, b = signup("upa@example.test"), signup("upb@example.test")
    assert a.post("/api/clipping/uploads", json={"filename": "x.mp4", "size": 10}).status_code == 400
    assert a.post("/api/clipping/uploads", json={"filename": "notes.pdf", "size": 10,
                                                 "rights_confirmed": True}).status_code == 400
    big = a.post("/api/clipping/uploads", json={"filename": "huge.mp4", "size": 50 * 1024 ** 3, "rights_confirmed": True})
    assert big.status_code == 413 and "GB" in big.json()["detail"]
    uid = a.post("/api/clipping/uploads", json={"filename": "x.mp4", "size": 10, "rights_confirmed": True}).json()["upload_id"]
    assert b.get(f"/api/clipping/uploads/{uid}").status_code == 404
    assert b.put(f"/api/clipping/uploads/{uid}?offset=0", content=b"0123456789").status_code == 404
    assert a.delete(f"/api/clipping/uploads/{uid}").json() == {"ok": True}


def test_pasted_youtube_link_gets_a_studio_guide_and_is_never_downloaded(client, monkeypatch):
    calls = []

    def fake_get(url, **kw):
        calls.append(url)
        return httpx.Response(200, json={"title": "My talk", "author_name": "Me",
                                         "thumbnail_url": "https://i.ytimg.com/vi/WZyRbnpGyzQ/hqdefault.jpg"})
    monkeypatch.setattr(sources.httpx, "get", fake_get)
    d = client.get("/api/clipping/link-info", params={"url": "https://youtu.be/WZyRbnpGyzQ?si=abc"}).json()
    assert d["kind"] == "platform" and d["platform"] == "youtube" and d["video_id"] == "WZyRbnpGyzQ"
    assert d["open_url"] == "https://studio.youtube.com/video/WZyRbnpGyzQ/edit"
    assert d["title"] == "My talk" and len(d["steps"]) == 3
    assert calls and calls[0].startswith("https://www.youtube.com/oembed")  # public details only
    for u in ("https://www.youtube.com/shorts/WZyRbnpGyzQ", "https://www.youtube.com/live/WZyRbnpGyzQ",
              "https://m.youtube.com/watch?v=WZyRbnpGyzQ&t=5"):
        assert sources.link_info(u)["video_id"] == "WZyRbnpGyzQ"
    assert client.get("/api/clipping/link-info", params={"url": "https://cdn.example.com/ep.mp4"}).json() == {"kind": "link"}
    r = client.post("/api/clipping/projects/link", json={"url": "https://youtu.be/WZyRbnpGyzQ", "rights_confirmed": True})
    assert r.status_code == 400  # the URL route still refuses platform links
