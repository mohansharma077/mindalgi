"""TikTok PULL_FROM_URL: signed, expiring one-video links, and the upload falling back to FILE_UPLOAD."""
from __future__ import annotations

import pytest

from app.models import TikTokAccount
from app.services import media, pull_links, tiktok


@pytest.fixture
def video_file():
    d = media.media_root() / "videos"
    d.mkdir(parents=True, exist_ok=True)
    f = d / "pull_test_clip.mp4"
    f.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 5000)
    yield f
    f.unlink(missing_ok=True)


def test_signed_link_serves_one_video_publicly_and_expires(client, video_file, monkeypatch):
    url = pull_links.url_for("videos/pull_test_clip.mp4")
    path = url.split("/api/", 1)[1]
    assert "pull_test_clip" not in url  # the path is encrypted, not readable or guessable
    r = client.get(f"/api/{path}")  # no sign-in needed: TikTok fetches it
    assert r.status_code == 200 and r.headers["content-type"] == "video/mp4" and len(r.content) == video_file.stat().st_size
    assert "no-store" in r.headers["cache-control"]
    assert client.head(f"/api/{path}").status_code == 200
    part = client.get(f"/api/{path}", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100
    # forged, tampered or other-file tokens get nothing
    assert client.get("/api/pull/not-a-token/video.mp4").status_code == 404
    assert client.get(f"/api/{path[:-20]}x{path[-19:]}").status_code == 404
    assert pull_links.resolve(pull_links._fernet().encrypt(b"pull:../viralmind.db").decode()) is None
    assert pull_links.resolve(pull_links._fernet().encrypt(b"videos/pull_test_clip.mp4").decode()) is None  # no prefix
    monkeypatch.setattr(pull_links, "TTL_S", -1)  # expired
    assert client.get(f"/api/{path}").status_code == 404


def test_upload_uses_pull_from_url_and_falls_back_to_file_upload(db, video_file, monkeypatch):
    acc = TikTokAccount(open_id="pull1", scopes="video.publish,video.upload", access_token_enc="x")
    db.add(acc)
    db.commit()
    monkeypatch.setattr(tiktok, "creator_info", lambda db, acc: {"privacy_level_options": ["SELF_ONLY"]})
    sent, puts = [], []

    def call(db, acc, method, path, json=None):
        sent.append(json["source_info"])
        if json["source_info"]["source"] == "PULL_FROM_URL" and fail_pull:
            raise tiktok.TikTokError("not verified", "url_ownership_unverified")
        return {"publish_id": "p1", "upload_url": "https://upload.example/x"}

    class R:
        status_code = 201
    monkeypatch.setattr(tiktok, "_call", call)
    monkeypatch.setattr(tiktok.httpx, "put", lambda *a, **k: puts.append(1) or R())
    try:
        fail_pull = False
        assert tiktok.upload_video(db, path=str(video_file), caption="c", mode="direct") == "p1"
        src = sent[-1]
        assert src["source"] == "PULL_FROM_URL" and "/api/pull/" in src["video_url"] and not puts  # nothing uploaded
        assert pull_links.resolve(src["video_url"].split("/api/pull/")[1].split("/")[0]) == video_file.resolve()

        fail_pull = True  # prefix not verified yet: the same post goes by file upload instead
        assert tiktok.upload_video(db, path=str(video_file), caption="c", mode="draft") == "p1"
        assert [s["source"] for s in sent[-2:]] == ["PULL_FROM_URL", "FILE_UPLOAD"] and puts
    finally:
        db.delete(acc)
        db.commit()
