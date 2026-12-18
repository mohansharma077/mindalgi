"""Cloudflare Workers AI images: request shape, 9:16 crop, provider choice and the free-background fallback.
Cloudflare is never called: httpx is replaced by fakes."""
from __future__ import annotations

import base64
import io

from PIL import Image

from app.providers import images
from app.security import Credential
from app.services import media


def _square_jpeg(colour=(200, 120, 40)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (1024, 1024), colour).save(buf, "JPEG")
    return buf.getvalue()


class _Resp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body
        self.headers = {"content-type": "application/json"}
        self.text = str(body)

    def json(self):
        return self._body


def test_cloudflare_image_request_and_crop(monkeypatch):
    seen = {}

    def fake_post(url, **kw):
        seen.update(url=url, **kw)
        return _Resp(200, {"success": True, "result": {"image": base64.b64encode(_square_jpeg()).decode()}})
    monkeypatch.setattr(images.httpx, "post", fake_post)
    png = images.cloudflare_image("a bronze warrior", "tok", "acc123")
    assert seen["url"] == "https://api.cloudflare.com/client/v4/accounts/acc123/ai/run/@cf/black-forest-labs/flux-1-schnell"
    assert seen["headers"]["Authorization"] == "Bearer tok"
    assert set(seen["json"]) == {"prompt", "steps"} and seen["json"]["steps"] <= 8 and len(seen["json"]["prompt"]) <= 2048
    assert Image.open(io.BytesIO(png)).size == (1080, 1920)


def test_cloudflare_errors_are_reported(monkeypatch):
    monkeypatch.setattr(images.httpx, "post", lambda url, **kw: _Resp(429, {"success": False, "errors": [
        {"code": 3036, "message": "daily free allocation used"}]}))
    try:
        images.cloudflare_image("x", "tok", "acc")
    except images.ImageProviderError as e:
        assert "429" in str(e) and "daily free allocation" in str(e)
    else:
        raise AssertionError("expected an error")
    try:
        images.cloudflare_image("x", "tok", None)
    except images.ImageProviderError as e:
        assert "account ID" in str(e)


def test_needs_both_settings_and_falls_back_to_free_background(db, monkeypatch):
    from app.security import set_secret

    def clear():
        for n in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"):
            db.query(Credential).filter_by(name=n).delete()
        db.commit()
    clear()
    try:
        set_secret(db, "CLOUDFLARE_API_TOKEN", "tok-test")
        db.commit()
        assert media.resolve_provider(db, "image") != "cloudflare"  # no account ID yet
        set_secret(db, "CLOUDFLARE_ACCOUNT_ID", "acc-test")
        db.commit()
        assert media.resolve_provider(db, "image") == "cloudflare"
        monkeypatch.setattr(images.httpx, "post", lambda url, **kw: _Resp(
            200, {"success": True, "result": {"image": base64.b64encode(_square_jpeg()).decode()}}))
        a = media.scene_image(db, prompt="cf test scene one", style="epic", script_id=None, scene_index=0)
        assert a.provider == "cloudflare" and not a.is_placeholder and a.cost_usd == 0
        monkeypatch.setattr(images.httpx, "post", lambda url, **kw: _Resp(429, {"success": False, "errors": [{"message": "limit"}]}))
        b = media.scene_image(db, prompt="cf test scene two", style="epic", script_id=None, scene_index=1)
        assert b.provider == "local" and b.is_placeholder  # the episode still renders
    finally:
        clear()
