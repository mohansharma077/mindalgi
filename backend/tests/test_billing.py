"""SaaS billing end to end: accounts, workspace isolation, Stripe checkout, renewals, upgrades, downgrades,
credit packs, refunds, payment failures, cancellation, annual plans, plan limits and admin controls.

Stripe is replaced by tests/fake_stripe.py; every state change still arrives through the real webhook
endpoint with a verified HMAC signature."""
from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

import app.models as models
from app import tenancy
from app.db import SessionLocal
from app.models import CreditLot, Idea, Subscription, User, Workspace
from app.security import set_secret
from app.services import billing, costs, credits, llm, plans
from app.services import stripe_gateway as sg

from fake_stripe import WEBHOOK_SECRET, FakeStripe


# ---------------------------------------------------------------- fixtures & helpers
# `fake` (the Stripe simulator) is a session fixture in conftest.py, shared by every test module.


@pytest.fixture(autouse=True)
def long_sessions(monkeypatch):
    """Time travel jumps whole months; keep test sign-ins alive across them (real sessions slide every 30 days)."""
    from app.services import accounts

    monkeypatch.setattr(accounts, "SESSION_DAYS", 3650)


def travel(days: float) -> None:
    models._clock_offset += timedelta(days=days)


def signup(email: str, name: str = "") -> TestClient:
    from app.main import app

    from conftest import verified_signup

    c = TestClient(app)
    verified_signup(c, email, name=name)
    return c


def ws_of(c: TestClient) -> int:
    return c.get("/api/auth/me").json()["workspace"]["id"]


def status(c: TestClient) -> dict:
    return c.get("/api/billing/status").json()


def subscribe(c: TestClient, fake: FakeStripe, plan: str, interval: str = "month") -> dict:
    r = c.post("/api/billing/checkout", json={"plan": plan, "interval": interval})
    assert r.status_code == 200, r.text
    return fake.complete_checkout(r.json()["id"])


def sub_id(c: TestClient) -> str:
    db = SessionLocal()
    try:
        return db.query(Subscription).filter_by(workspace_id=ws_of(c)).one().stripe_subscription_id
    finally:
        db.close()


# ---------------------------------------------------------------- accounts & isolation
def test_signup_login_and_password_rules(client):
    from app.main import app

    c = TestClient(app)
    assert c.post("/api/auth/signup", json={"email": "weak@example.test", "password": "short"}).status_code == 400
    assert c.post("/api/auth/signup", json={"email": "not-an-email", "password": "a-long-password-123"}).status_code == 400
    assert c.get("/api/ideas").status_code == 401  # studio needs a session
    c = signup("first.login@example.test")
    assert c.post("/api/auth/signup", json={"email": "first.login@example.test",
                                           "password": "a-long-password-123"}).status_code == 409
    c2 = TestClient(app)
    assert c2.post("/api/auth/login", json={"email": "first.login@example.test", "password": "wrong-password!"}).status_code == 401
    assert c2.post("/api/auth/login", json={"email": "first.login@example.test", "password": "a-long-password-123"}).status_code == 200
    me = c2.get("/api/auth/me").json()
    assert me["billing"]["plan"] == "free" and me["workspace"]["role"] == "owner" and not me["user"]["is_admin"]
    db = SessionLocal()
    u = db.query(User).filter_by(email="first.login@example.test").one()
    assert u.password_hash.startswith("scrypt$") and "a-long-password" not in u.password_hash
    db.close()


def test_workspaces_are_isolated(client):
    a, b = signup("iso.a@example.test"), signup("iso.b@example.test")
    db = SessionLocal()
    wa, wb = ws_of(a), ws_of(b)
    tenancy.scope(db, wa)
    db.add(Idea(title="A's secret idea"))
    db.commit()
    ida = db.query(Idea).filter_by(title="A's secret idea").one().id
    tenancy.scope(db, wb)
    assert db.query(Idea).filter_by(title="A's secret idea").first() is None
    assert db.get(Idea, ida) is None  # primary-key lookups are filtered too
    assert db.query(Idea).filter_by(id=ida).update({"title": "hijacked"}) == 0  # and bulk updates
    db.close()
    titles = [i["title"] for i in b.get("/api/ideas").json()["items"]]
    assert "A's secret idea" not in titles
    assert "A's secret idea" in [i["title"] for i in a.get("/api/ideas").json()["items"]]
    assert b.get(f"/api/ideas/{ida}").status_code == 404


def test_new_rows_cannot_be_written_into_another_workspace():
    db = SessionLocal()
    tenancy.scope(db, 1)
    db.add(Idea(title="x", workspace_id=999))
    with pytest.raises(PermissionError):
        db.commit()
    db.rollback()
    db.close()


def test_free_plan_gets_monthly_credits_and_non_admins_are_kept_out(client):
    c = signup("free.user@example.test")
    st = status(c)
    assert st["plan"]["code"] == "free" and st["balance"] == 100
    assert c.get("/api/admin/overview").status_code == 403
    assert c.get("/api/credentials").status_code == 403
    assert c.put("/api/settings/billing", json={"value": {"credits_per_usd": 1}}).status_code == 403
    travel(32)
    try:
        assert status(c)["balance"] == 100  # new cycle: old Free credits expired, fresh 100 granted
    finally:
        travel(-32)


def test_concurrent_requests_grant_each_cycle_once(client):
    """The studio loads several endpoints at once; each must not grant the month's credits again."""
    import threading

    c = signup("parallel@example.test")
    ws = ws_of(c)
    travel(32)
    try:
        errors: list = []

        def hit():
            try:
                db = SessionLocal()
                credits.balance(db, ws)
                db.close()
            except Exception as e:  # pragma: no cover - reported below
                errors.append(e)

        threads = [threading.Thread(target=hit) for _ in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert not errors, errors
        db = SessionLocal()
        grants = db.query(CreditLot).filter_by(workspace_id=ws, source="plan").count()
        db.close()
        assert grants == 2 and status(c)["balance"] == 100  # first month + exactly one renewal
    finally:
        travel(-32)


# ---------------------------------------------------------------- purchase
def test_pricing_is_public_and_complete(client, fake):
    from app.main import app

    d = TestClient(app).get("/api/billing/plans").json()
    codes = [p["code"] for p in d["plans"]]
    assert codes == ["free", "starter", "creator_pro", "studio", "agency"]
    assert all(p["stripe_ready"] for p in d["plans"]) and all(k["stripe_ready"] for k in d["packs"])
    assert {e["group"] for e in d["estimates"]} >= {"AI video", "Voice", "Writing", "Clipping"}
    # lookup keys moved to the current prices; every paid plan has monthly + annual prices in GBP
    assert sum(1 for p in fake.prices.values() if p.get("recurring")) == 8
    assert all(p["currency"] == "gbp" and p["tax_behavior"] == "inclusive" for p in fake.prices.values())


def test_checkout_purchase_is_applied_only_from_stripe(client, fake):
    c = signup("buyer@example.test")
    r = c.post("/api/billing/checkout", json={"plan": "creator_pro", "interval": "month"})
    assert r.status_code == 200 and r.json()["url"].startswith("https://checkout.stripe")
    session_id = r.json()["id"]
    # Coming back to /billing?checkout=success alone changes nothing: the session isn't paid yet.
    assert c.post("/api/billing/checkout/verify", json={"session_id": session_id}).json()["status"] == "open"
    assert status(c)["plan"]["code"] == "free"
    # A forged webhook (wrong secret) is rejected.
    forged = {"id": "evt_forged", "type": "invoice.paid", "created": 0, "data": {"object": {"id": "in_x"}}}
    assert fake.post(forged, secret="whsec_wrong").status_code == 400
    fake.complete_checkout(session_id, deliver_twice=True)  # Stripe may deliver an event more than once
    st = status(c)
    assert st["plan"]["code"] == "creator_pro" and st["status"] == "active" and st["renews"]
    assert st["balance"] == 2000, st  # Free credits replaced by the plan's, granted exactly once
    assert st["current_period_end"]
    # A second checkout while subscribed is refused (change plan instead)
    assert c.post("/api/billing/checkout", json={"plan": "studio", "interval": "month"}).status_code == 400
    pays = c.get("/api/billing/payments").json()
    assert pays[0]["status"] == "paid" and pays[0]["amount_pence"] == 2400


def test_usage_charges_real_provider_cost_and_renewal_resets_credits(client, fake):
    c = signup("renewer@example.test")
    subscribe(c, fake, "starter")
    ws = ws_of(c)
    db = SessionLocal()
    tenancy.scope(db, ws)
    costs.record(db, provider="runway", model="runway:gen4_turbo-i2v", operation="i2v", cost_usd=0.25,
                 output_units=5, unit_type="second")
    rec_credits = plans.credits_for_usd(db, 0.25)
    assert rec_credits == 63  # $0.25 x 250 credits/$, rounded up
    db.close()
    assert status(c)["balance"] == 600 - 63
    wallet = c.get("/api/billing/wallet").json()
    assert wallet["cycle_usage"]["by_kind"]["ai_video"]["credits"] == 63
    assert wallet["ai_video_seconds"] == {"used": 5.0, "limit": 60}
    travel(31)
    try:
        fake.renew(sub_id(c))
        st = status(c)
        assert st["balance"] == 600, st  # unused credits expired, fresh allowance (no rollover)
        kinds = [e["kind"] for e in c.get("/api/billing/wallet").json()["ledger"]]
        assert "expiry" in kinds and kinds.count("plan_grant") >= 2
    finally:
        travel(-31)


def test_upgrade_is_immediate_and_prorated(client, fake):
    c = signup("upgrader@example.test")
    subscribe(c, fake, "starter")
    travel(15)
    try:
        r = c.post("/api/billing/change", json={"plan": "studio", "interval": "month"})
        assert r.status_code == 200 and r.json()["status"] == "upgraded", r.text
        fake.flush()
        st = status(c)
        assert st["plan"]["code"] == "studio"
        extra = st["balance"] - 600
        assert 2300 < extra < 2700, st  # (5500 - 600) x ~half the cycle left
        assert sum(1 for p in c.get("/api/billing/payments").json() if p["status"] == "paid") == 2
    finally:
        travel(-15)


def test_failed_upgrade_payment_changes_nothing(client, fake):
    c = signup("declined@example.test")
    subscribe(c, fake, "starter")
    fake.card_ok = False
    try:
        r = c.post("/api/billing/change", json={"plan": "agency", "interval": "month"})
        assert r.json()["status"] == "payment_required" and r.json()["invoice_url"]
        assert status(c)["plan"]["code"] == "starter" and status(c)["balance"] == 600
    finally:
        fake.card_ok = True


def test_downgrade_waits_for_period_end(client, fake):
    c = signup("downgrader@example.test")
    subscribe(c, fake, "studio")
    r = c.post("/api/billing/change", json={"plan": "starter", "interval": "month"})
    assert r.json()["status"] == "scheduled"
    st = status(c)
    assert st["plan"]["code"] == "studio" and st["pending_plan"] == "starter" and st["balance"] == 5500
    travel(31)
    try:
        fake.renew(sub_id(c))
        st = status(c)
        assert st["plan"]["code"] == "starter" and st["pending_plan"] is None and st["balance"] == 600, st
    finally:
        travel(-31)


def test_scheduled_downgrade_can_be_cancelled(client, fake):
    c = signup("undo.downgrade@example.test")
    subscribe(c, fake, "creator_pro")
    c.post("/api/billing/change", json={"plan": "starter", "interval": "month"})
    assert status(c)["pending_plan"] == "starter"
    assert c.post("/api/billing/pending/cancel").status_code == 200
    assert status(c)["pending_plan"] is None
    assert fake.subs[sub_id(c)]["schedule"] is None


# ---------------------------------------------------------------- packs & refunds
def test_credit_pack_purchase_survives_renewal_and_refund_claws_back(client, fake):
    c = signup("packs@example.test")
    subscribe(c, fake, "starter")
    r = c.post("/api/billing/packs/pack_500/checkout")
    assert r.status_code == 200
    sid = r.json()["id"]
    fake.complete_checkout(sid, deliver_twice=True)
    st = status(c)
    assert st["balance"] == 1100 and st["plan"]["code"] == "starter"  # plan unchanged
    assert st["buckets"] == {"plan": 600.0, "pack": 500.0}
    ws = ws_of(c)
    # usage spends plan credits first (they expire sooner)
    db = SessionLocal()
    credits.charge(db, 650, "ai_video", "big render", None, None, workspace_id=ws,
                   enforce_limits=False)  # this test is about spend order, not the daily cap
    assert credits.buckets(db, ws) == {"pack": 450.0}
    db.close()
    travel(31)
    try:
        fake.renew(sub_id(c))
        assert status(c)["buckets"] == {"plan": 600.0, "pack": 450.0}  # packs don't expire with the cycle
    finally:
        travel(-31)
    fake.refund_checkout(sid, 400)  # half refunded -> 250 credits taken back (still unused)
    assert status(c)["buckets"]["pack"] == 200.0
    pay = next(p for p in c.get("/api/billing/payments").json() if p["kind"] == "pack")
    assert pay["status"] == "partially_refunded"


# ---------------------------------------------------------------- failures & cancellation
def test_payment_failure_grace_then_back_to_free(client, fake):
    c = signup("dunning@example.test")
    subscribe(c, fake, "creator_pro")
    travel(31)
    try:
        fake.renew(sub_id(c), paid=False)
        st = status(c)
        assert st["status"] == "past_due" and st["grace_until"] and st["plan"]["code"] == "creator_pro"
        assert st["balance"] == 0  # last cycle's credits expired; no new credits until paid
        travel(3)
        fake.retry_payment(sub_id(c), paid=True)  # Smart Retries succeed
        st = status(c)
        assert st["status"] == "active" and st["balance"] == 2000 and st["grace_until"] is None
        travel(31)
        fake.renew(sub_id(c), paid=False)
        travel(8)  # past the 7-day grace period
        st = status(c)
        assert st["status"] == "past_due" and st["plan"]["code"] == "free"
        fake.retry_payment(sub_id(c), paid=False)  # Stripe gives up and cancels
        st = status(c)
        assert st["status"] == "canceled" and st["plan"]["code"] == "free"
        assert st["balance"] == 100  # a Free cycle starts
        assert any("Payment failed" in n["title"] for n in c.get("/api/notifications").json()["items"])
    finally:
        models._clock_offset = timedelta(0)


def test_cancel_at_period_end_resume_and_resubscribe(client, fake):
    c = signup("canceller@example.test")
    subscribe(c, fake, "starter")
    c.post("/api/billing/packs/pack_500/checkout")
    fake.complete_checkout(list(fake.sessions)[-1])
    assert c.post("/api/billing/cancel").json()["status"] == "cancel_scheduled"
    fake.flush()
    st = status(c)
    assert st["cancel_at_period_end"] and not st["renews"] and st["plan"]["code"] == "starter"
    assert c.post("/api/billing/resume").status_code == 200
    fake.flush()
    assert not status(c)["cancel_at_period_end"]
    c.post("/api/billing/cancel")
    fake.flush()
    travel(31)
    try:
        fake.renew(sub_id(c))  # period ends -> Stripe deletes the subscription
        st = status(c)
        assert st["status"] == "canceled" and st["plan"]["code"] == "free"
        assert st["buckets"].get("pack") == 500.0  # purchased credits kept
        subscribe(c, fake, "creator_pro")  # can subscribe again
        assert status(c)["plan"]["code"] == "creator_pro"
    finally:
        travel(-31)


def test_annual_plan_grants_credits_monthly(client, fake):
    c = signup("annual@example.test")
    subscribe(c, fake, "starter", "year")
    st = status(c)
    assert st["interval"] == "year" and st["balance"] == 600
    pays = c.get("/api/billing/payments").json()
    assert pays[0]["amount_pence"] == 9000
    travel(31)
    try:
        st = status(c)
        assert st["balance"] == 600 and st["plan"]["code"] == "starter"  # month 2's credits, no invoice needed
        travel(31)
        assert status(c)["balance"] == 600
        r = c.post("/api/billing/change", json={"plan": "starter", "interval": "month"})
        assert r.json()["status"] == "scheduled"  # annual -> monthly waits for the end of the paid year
    finally:
        travel(-62)


# ---------------------------------------------------------------- plan limits & profit protection
def test_premium_models_and_limits_follow_the_plan(client, fake):
    c = signup("limits@example.test")
    ws = ws_of(c)
    db = SessionLocal()
    tenancy.scope(db, ws)
    assert llm.model_for(db, "premium") == plans.STANDARD_LLM  # Free: Claude Sonnet instead of Opus
    with pytest.raises(costs.PlanLimit):
        costs.guard(db, 1.4, "Kling clip", price_key="fal:kling-v3-pro-t2v", confirmed=True)
    with pytest.raises(credits.InsufficientCredits):
        costs.guard(db, 1.0, "big Claude job", price_key="claude-sonnet-5-5", confirmed=True)  # 250 > 50 credits
    with pytest.raises(costs.PlanLimit):
        costs.guard(db, 0.75, "15 s clip", price_key="runway:gen4_turbo-i2v", ai_video_seconds=15, confirmed=True)
    db.close()
    subscribe(c, fake, "creator_pro")
    db = SessionLocal()
    tenancy.scope(db, ws)
    assert llm.model_for(db, "premium") == "claude-opus-5-5"
    costs.guard(db, 1.4, "Kling clip", price_key="fal:kling-v3-pro-t2v", ai_video_seconds=10, confirmed=True)
    db.close()


def test_job_slots_and_seats_follow_the_plan(client, fake):
    from app import worker

    c = signup("slots@example.test")
    ws = ws_of(c)
    db = SessionLocal()
    tenancy.scope(db, ws)
    worker.enqueue(db, "clip_analyse", {"project_id": 0})
    with pytest.raises(costs.PlanLimit):
        worker.enqueue(db, "clip_analyse", {"project_id": 0})  # Free: 1 job at a time
    from app.models import Job
    db.query(Job).filter_by(workspace_id=ws).delete()
    db.commit()
    db.close()
    r = c.post("/api/team/invites", json={"email": "mate@example.test", "role": "editor"})
    assert r.status_code == 403  # Free has 1 seat
    subscribe(c, fake, "studio")
    r = c.post("/api/team/invites", json={"email": "mate@example.test", "role": "viewer"})
    assert r.status_code == 200
    token = r.json()["link"].rsplit("/", 1)[1]
    from app.main import app

    from conftest import verified_signup

    mate = TestClient(app)
    verified_signup(mate, "mate@example.test", invite_token=token)
    me = mate.get("/api/auth/me").json()
    assert me["workspace"]["id"] == ws and me["workspace"]["role"] == "viewer"
    assert mate.post("/api/ideas", json={"title": "x"}).status_code == 403  # viewers can't change things
    assert mate.post("/api/billing/cancel").status_code == 403
    team = c.get("/api/team").json()
    assert team["seats"] == 5 and len(team["members"]) == 2


def test_admin_protects_margins(client, fake):
    r = client.get("/api/admin/plans")
    assert r.status_code == 200
    econ = r.json()["economics"]
    paid = [e for e in econ if e["net_pence"] > 0]
    assert paid and all(e["ok"] and e["margin"] >= 0.4 for e in paid), [e for e in paid if not e["ok"]]
    # unlimited / absurd allowances are refused
    assert client.put("/api/admin/plans/agency", json={"values": {"monthly_credits": 10 ** 9}}).status_code == 400
    assert client.put("/api/admin/plans/starter", json={"values": {"price_month_pence": 0}}).status_code == 400
    # changing a price marks the plan out of sync; sync creates a new price and archives the old one
    old = client.get("/api/admin/plans").json()["plans"][1]["stripe_price_month_id"]
    r = client.put("/api/admin/plans/starter", json={"values": {"price_month_pence": 1000}})
    assert r.json()["needs_stripe_sync"]
    assert client.post("/api/admin/stripe/sync").status_code == 200
    new = client.get("/api/admin/plans").json()["plans"][1]["stripe_price_month_id"]
    assert new != old and fake.prices[old]["active"] is False and fake.prices[new]["unit_amount"] == 1000
    client.put("/api/admin/plans/starter", json={"values": {"price_month_pence": 900}})
    client.post("/api/admin/stripe/sync")
    ov = client.get("/api/admin/overview").json()
    assert ov["paying_workspaces"] >= 1 and ov["mrr_pence"] > 0 and ov["stripe"]["webhook_secret"]
    users = client.get("/api/admin/users").json()
    assert any(u["email"] == "buyer@example.test" for u in users)
    target = next(u for u in users if u["email"] == "free.user@example.test")["workspaces"][0]["id"]
    r = client.post(f"/api/admin/workspaces/{target}/grant", json={"credits": 25, "reason": "support goodwill"})
    assert r.status_code == 200 and r.json()["balance"] == 125


def test_webhook_events_are_idempotent(client, fake):
    db = SessionLocal()
    n_lots = db.query(CreditLot).count()
    db.close()
    for ev in fake.delivered[-5:]:
        assert fake.post(ev).json()["result"] == "duplicate"
    db = SessionLocal()
    assert db.query(CreditLot).count() == n_lots
    assert db.query(Workspace).count() >= 10
    db.close()
