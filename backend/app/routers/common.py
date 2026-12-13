from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import inspect


# Never serialised, whatever the caller asks for: hashes, encrypted secrets and tokens stay on the server.
ALWAYS_EXCLUDED = {"password_hash", "token_hash", "encrypted_value", "access_token_enc", "refresh_token_enc",
                   "secret", "api_key"}


def to_dict(obj, exclude: set[str] | None = None) -> dict:
    exclude = (exclude or set()) | ALWAYS_EXCLUDED
    out = {}
    for c in inspect(obj).mapper.column_attrs:
        if c.key in exclude:
            continue
        v = getattr(obj, c.key)
        out[c.key] = v.isoformat() if isinstance(v, (datetime, date)) else v
    return out


def media_url(rel: str | None) -> str | None:
    return f"/api/media/{rel}" if rel else None
