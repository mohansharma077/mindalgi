"""Mindalgi API server."""
from __future__ import annotations

import logging
import uuid
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import BACKEND_DIR, get_settings

load_dotenv(BACKEND_DIR / ".env")  # so provider keys in .env are visible to os.environ lookups

from . import worker  # noqa: E402
from .db import init_db  # noqa: E402
from . import tenancy  # noqa: E402,F401  (workspace isolation hooks)
from .deps import studio_access  # noqa: E402
from .modules import all_modules  # noqa: E402
from .routers import admin, auth, billing, content, core, distribution, pull  # noqa: E402
from .security import redact, require_access  # noqa: E402


def _install_log_redaction() -> None:
    """Every log record (ours, uvicorn's, libraries') passes through `redact` before any handler formats it,
    so a key that ends up in a message, an argument or a traceback is written as [redacted]."""
    base = logging.getLogRecordFactory()
    if getattr(base, "_mindalgi_redacting", False):
        return

    def factory(*args, **kwargs):
        rec = base(*args, **kwargs)
        try:
            # Redact the message and each argument in place, keeping the arguments' shape: some formatters
            # (uvicorn's access log) read record.args directly.
            if isinstance(rec.msg, str):
                rec.msg = redact(rec.msg)
            if isinstance(rec.args, tuple):
                rec.args = tuple(redact(a) if isinstance(a, str) else a for a in rec.args)
            elif isinstance(rec.args, dict):
                rec.args = {k: redact(v) if isinstance(v, str) else v for k, v in rec.args.items()}
            if rec.exc_info and rec.exc_info[0] is not None:
                rec.exc_text = redact("".join(__import__("traceback").format_exception(*rec.exc_info)).rstrip())
        except Exception:  # noqa: BLE001 - logging must never fail
            pass
        return rec

    factory._mindalgi_redacting = True  # type: ignore[attr-defined]
    logging.setLogRecordFactory(factory)


_install_log_redaction()
from .services.billing import BillingError  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402
from .services.costs import BudgetExceeded, ConfirmationRequired, PlanLimit  # noqa: E402
from .services.credits import InsufficientCredits  # noqa: E402
from .services import llm as _llm  # noqa: E402
from .services import ratelimit  # noqa: E402
from .services.media import MediaError  # noqa: E402
from .services.publishing import PublishError  # noqa: E402
from .services.render import RenderError  # noqa: E402
from .services.tiktok import TikTokError  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    _record_stripe_mode()
    if settings.worker_enabled:
        worker.start()
        for m in all_modules():
            if m.on_start:
                m.on_start()
    yield
    for m in all_modules():
        if m.on_stop:
            m.on_stop()
    worker.stop()


def _record_stripe_mode() -> None:
    """Note which Stripe mode the saved ids belong to (and clear them if the key's mode changed while down)."""
    from .db import SessionLocal
    from .services import stripe_gateway

    db = SessionLocal()
    try:
        stripe_gateway.ensure_mode(db)
    except Exception:  # noqa: BLE001 - never block start-up on this
        logging.getLogger("mindalgi.api").exception("Could not check the Stripe mode")
    finally:
        db.close()


app = FastAPI(title="Mindalgi API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[settings.frontend_origin], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])

_hits: dict[str, deque] = defaultdict(deque)


_NO_STORE = ("/api/auth", "/api/admin", "/api/credentials", "/api/billing", "/api/permissions")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.url.path.startswith(_NO_STORE):
        resp.headers["Cache-Control"] = "no-store"  # account and admin data never sits in a shared/browser cache
    return resp


@app.middleware("http")
async def rate_limit(request: Request, call_next):
    if request.url.path.startswith("/api/") and not request.url.path.startswith(("/api/media/", "/api/pull/")):
        ip = ratelimit.client_ip(request)  # the visitor, not the local proxy every request arrives through
        now = time.time()
        q = _hits[ip]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= settings.rate_limit_per_minute:
            return JSONResponse({"detail": "Rate limit exceeded"}, status_code=429)
        q.append(now)
    return await call_next(request)


@app.exception_handler(ConfirmationRequired)
async def _confirm(_, e: ConfirmationRequired):
    return JSONResponse({"detail": {"needs_confirmation": True, "estimate_usd": round(e.estimate, 4),
                                    "credits": e.credits, "description": e.description}}, status_code=409)


@app.exception_handler(InsufficientCredits)
async def _no_credits(_, e: InsufficientCredits):
    return JSONResponse({"detail": {"insufficient_credits": True, "needed": e.needed, "balance": e.balance,
                                    "message": str(e)}}, status_code=402)


@app.exception_handler(PlanLimit)
async def _plan_limit(_, e: PlanLimit):
    return JSONResponse({"detail": {"plan_limit": True, "message": str(e)}}, status_code=403)


@app.exception_handler(BudgetExceeded)
async def _budget(_, e: BudgetExceeded):
    return JSONResponse({"detail": {"budget_exceeded": True, "message": str(e), "estimate_usd": round(e.estimate, 4),
                                    "remaining_usd": round(e.remaining, 4)}}, status_code=402)


for exc, code in ((_llm.LLMError, 502), (BillingError, 400), (PublishError, 400), (TikTokError, 400), (MediaError, 500), (RenderError, 500)):
    async def _h(_, e, code=code):
        return JSONResponse({"detail": redact(str(e))}, status_code=code)  # provider errors can echo keys
    app.add_exception_handler(exc, _h)

_log = logging.getLogger("mindalgi.api")


@app.exception_handler(OperationalError)
async def _db_unavailable(request: Request, e: OperationalError):
    # e.g. "database is locked" while another long write runs: temporary, so say so instead of a bare 500.
    _log.error("Database unavailable on %s %s: %s", request.method, request.url.path, e.orig)
    return JSONResponse({"detail": "The database is busy right now. Please try again in a moment."}, status_code=503)


@app.exception_handler(Exception)
async def _unexpected(request: Request, e: Exception):
    """Last resort: log the full traceback with a reference and return JSON the UI can show."""
    ref = uuid.uuid4().hex[:8]
    _log.exception("Unhandled error %s on %s %s", ref, request.method, request.url.path)
    return JSONResponse({"detail": f"Something went wrong on our side (reference {ref}). It has been logged.",
                         "error_id": ref}, status_code=500)


# Public: sign-in, pricing, Stripe webhook. Account/billing/admin routes authenticate per endpoint.
for r in (auth.router, billing.public, billing.router, admin.router):
    app.include_router(r, dependencies=[Depends(require_access)] if r is not billing.public else [])
# Public by design: one-video links TikTok fetches for PULL_FROM_URL; each is signed and expires (services/pull_links).
app.include_router(pull.router)
# The studio: signed-in members only, scoped to their active workspace.
for r in (core.router, content.router, distribution.router):
    app.include_router(r, dependencies=[Depends(require_access), Depends(studio_access)])
# Product modules: their studio routes get the same sign-in and workspace checks; their admin routes check
# platform admin themselves.
for m in all_modules():
    for r in m.studio_routers:
        app.include_router(r, dependencies=[Depends(require_access), Depends(studio_access)])
    for r in m.admin_routers:
        app.include_router(r, dependencies=[Depends(require_access)])
