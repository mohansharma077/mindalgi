"""Thin wrapper around the official Stripe SDK (stripe-python, API version pinned by the SDK).

Everything returns plain dicts. Tests replace the gateway with an in-memory fake via `set_override()`;
webhook signatures are always verified with the real Stripe library.
"""
from __future__ import annotations

import json

import stripe
from sqlalchemy.orm import Session

from ..security import get_secret


class StripeNotConfigured(Exception):
    pass


class StripeError(Exception):
    pass


def _d(obj) -> dict:
    if obj is None:
        return {}
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    return json.loads(str(obj))


class Gateway:
    def __init__(self, api_key: str):
        self.live = api_key.startswith(("sk_live", "rk_live"))
        self.c = stripe.StripeClient(api_key, max_network_retries=2)

    def _call(self, fn, *a, **kw) -> dict:
        try:
            return _d(fn(*a, **kw))
        except stripe.StripeError as e:  # surface Stripe's own message, never the key
            raise StripeError(getattr(e, "user_message", None) or str(e)) from e

    # customers / checkout / portal
    def create_customer(self, params: dict) -> dict:
        return self._call(self.c.v1.customers.create, params)

    def create_checkout(self, params: dict) -> dict:
        return self._call(self.c.v1.checkout.sessions.create, params)

    def retrieve_checkout(self, session_id: str) -> dict:
        return self._call(self.c.v1.checkout.sessions.retrieve, session_id)

    def create_portal(self, params: dict) -> dict:
        return self._call(self.c.v1.billing_portal.sessions.create, params)

    def create_portal_configuration(self, params: dict) -> dict:
        return self._call(self.c.v1.billing_portal.configurations.create, params)

    def update_portal_configuration(self, cid: str, params: dict) -> dict:
        return self._call(self.c.v1.billing_portal.configurations.update, cid, params)

    # subscriptions
    def retrieve_subscription(self, sid: str) -> dict:
        return self._call(self.c.v1.subscriptions.retrieve, sid)

    def update_subscription(self, sid: str, params: dict) -> dict:
        return self._call(self.c.v1.subscriptions.update, sid, params)

    def create_schedule(self, params: dict) -> dict:
        return self._call(self.c.v1.subscription_schedules.create, params)

    def retrieve_schedule(self, sid: str) -> dict:
        return self._call(self.c.v1.subscription_schedules.retrieve, sid)

    def update_schedule(self, sid: str, params: dict) -> dict:
        return self._call(self.c.v1.subscription_schedules.update, sid, params)

    def release_schedule(self, sid: str) -> dict:
        return self._call(self.c.v1.subscription_schedules.release, sid)

    def retrieve_invoice(self, iid: str) -> dict:
        return self._call(self.c.v1.invoices.retrieve, iid)

    # catalogue
    def create_product(self, params: dict) -> dict:
        return self._call(self.c.v1.products.create, params)

    def update_product(self, pid: str, params: dict) -> dict:
        return self._call(self.c.v1.products.update, pid, params)

    def create_price(self, params: dict) -> dict:
        return self._call(self.c.v1.prices.create, params)

    def update_price(self, pid: str, params: dict) -> dict:
        return self._call(self.c.v1.prices.update, pid, params)


_override: Gateway | None = None


def set_override(gw) -> None:
    """Tests: use an in-memory fake instead of the network."""
    global _override
    _override = gw


def configured(db: Session) -> bool:
    return _override is not None or bool(get_secret(db, "STRIPE_SECRET_KEY"))


def webhook_configured(db: Session) -> bool:
    return bool(get_secret(db, "STRIPE_WEBHOOK_SECRET"))


def get(db: Session) -> Gateway:
    if _override is not None:
        return _override
    key = get_secret(db, "STRIPE_SECRET_KEY")
    if not key:
        raise StripeNotConfigured("Stripe is not configured: an admin must add STRIPE_SECRET_KEY in Settings → Credentials")
    ensure_mode(db)
    return Gateway(key)


def ensure_mode(db: Session) -> dict | None:
    """Test and live mode are separate Stripe worlds: a product, price, customer or subscription id from one
    doesn't exist in the other. Remember which mode the saved ids belong to, and when the key's mode changes
    clear them so the next catalogue sync and checkout create fresh ones in the new mode."""
    from . import billing
    from .app_settings import get_setting, update_setting

    now = mode(db)
    if now is None or _override is not None:
        return None
    saved = get_setting(db, "billing").get("stripe_ids_mode")
    if saved == now:
        return None
    cleared = billing.forget_stripe_ids(db, saved, now) if saved else None
    update_setting(db, "billing", {"stripe_ids_mode": now})
    return cleared


def mode(db: Session) -> str | None:
    if _override is not None:
        return "test"
    key = get_secret(db, "STRIPE_SECRET_KEY") or ""
    return "live" if key.startswith(("sk_live", "rk_live")) else ("test" if key else None)


def verify_event(db: Session, payload: bytes, signature: str | None) -> dict:
    """Verify Stripe's signature (HMAC-SHA256, 5-minute tolerance) and return the event as a dict."""
    secret = get_secret(db, "STRIPE_WEBHOOK_SECRET")
    if not secret:
        raise StripeNotConfigured("STRIPE_WEBHOOK_SECRET is not configured")
    if not signature:
        raise ValueError("Missing Stripe-Signature header")
    try:
        stripe.WebhookSignature.verify_header(payload.decode("utf-8"), signature, secret, tolerance=300)
    except stripe.SignatureVerificationError as e:
        raise ValueError("Invalid Stripe signature") from e
    return json.loads(payload)
