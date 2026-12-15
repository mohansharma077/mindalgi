"""Switching the Stripe key between test and live mode must not reuse ids from the other mode."""
from app.services import stripe_gateway as sg


def test_switching_to_live_key_clears_test_ids_and_ignores_test_events(client):
    from app import tenancy
    from app.db import SessionLocal
    from app.models import CreditPack, Plan, Subscription
    from app.security import delete_secret, get_secret, set_secret
    from app.services import billing
    from app.services.app_settings import get_setting, update_setting

    db = SessionLocal()
    tenancy.scope(db, None)
    saved_override, saved_key = sg._override, get_secret(db, "STRIPE_SECRET_KEY")
    try:
        sg.set_override(None)
        set_secret(db, "STRIPE_SECRET_KEY", "sk_test_" + "x" * 24)
        update_setting(db, "billing", {"stripe_ids_mode": None, "portal_configuration_id": "bpc_test"})
        assert sg.ensure_mode(db) is None and get_setting(db, "billing")["stripe_ids_mode"] == "test"

        with tenancy.unscoped(db):
            plan = db.query(Plan).filter_by(code="starter").one()
            plan.stripe_product_id, plan.stripe_price_month_id, plan.synced_month_pence = "prod_t", "price_t", 900
            pack = db.query(CreditPack).first()
            pack.stripe_product_id, pack.stripe_price_id = "prod_k", "price_k"
            sub = db.query(Subscription).filter_by(workspace_id=1).one()
            sub.stripe_customer_id, sub.stripe_subscription_id = "cus_t", "sub_t"
            before = (sub.plan_code, sub.status)
            sub.plan_code, sub.status = "starter", "canceled"  # a test subscription that already ended
            db.commit()

            set_secret(db, "STRIPE_SECRET_KEY", "sk_live_" + "x" * 24)
            cleared = sg.ensure_mode(db)
            assert cleared["plans"] >= 1 and cleared["packs"] >= 1 and cleared["customers"] >= 1
            db.expire_all()
            assert db.query(Plan).filter_by(code="starter").one().stripe_price_month_id is None
            assert db.get(CreditPack, pack.id).stripe_price_id is None
            after = db.query(Subscription).filter_by(workspace_id=1).one()
            assert after.stripe_customer_id is None and (after.plan_code, after.status) == ("free", "free")
            billing_cfg = get_setting(db, "billing")
            assert billing_cfg["stripe_ids_mode"] == "live" and billing_cfg["portal_configuration_id"] is None
            assert sg.ensure_mode(db) is None  # nothing more to do once recorded

            r = billing.handle_event(db, {"id": "evt_testmode_1", "type": "invoice.paid", "livemode": False,
                                          "created": 0, "data": {"object": {}}})
            assert r.startswith("ignored")
    finally:
        sg.set_override(saved_override)
        if saved_key:
            set_secret(db, "STRIPE_SECRET_KEY", saved_key)
        else:
            delete_secret(db, "STRIPE_SECRET_KEY")
        update_setting(db, "billing", {"stripe_ids_mode": None})
        db.close()


def test_admin_refuses_values_that_are_not_stripe_keys(client):
    url = "/api/admin/integrations/credentials/"
    r = client.put(url + "STRIPE_SECRET_KEY", json={"value": "Copy this key now, you won't be able to see it again."})
    assert r.status_code == 400 and "sk_live_" in r.json()["detail"]
    r = client.put(url + "STRIPE_WEBHOOK_SECRET", json={"value": "sk_live_abc"})
    assert r.status_code == 400 and "whsec_" in r.json()["detail"]


def test_test_payments_leave_billing_history_once_live(client):
    from app.db import SessionLocal, _backfill_payment_mode
    from app.models import Payment
    from app.security import delete_secret, get_secret, set_secret

    db = SessionLocal()
    ws = client.get("/api/auth/me").json()["workspace"]["id"]
    saved_override, saved_key = sg._override, get_secret(db, "STRIPE_SECRET_KEY")
    old = Payment(workspace_id=ws, kind="subscription", stripe_id="in_mode_test_1", amount_pence=900, status="paid",
                  description="Starter subscription", invoice_url="https://invoice.stripe.com/i/acct_x/test_abc")
    real = Payment(workspace_id=ws, kind="pack", stripe_id="cs_live_mode_1", amount_pence=800, status="paid",
                   description="500 credits pack")
    db.add_all([old, real])
    db.commit()
    try:
        _backfill_payment_mode()
        db.expire_all()
        assert db.get(Payment, old.id).livemode is False and db.get(Payment, real.id).livemode is True

        sg.set_override(None)
        set_secret(db, "STRIPE_SECRET_KEY", "sk_live_" + "y" * 24)
        ids = {p["id"] for p in client.get("/api/billing/payments").json()}
        assert real.id in ids and old.id not in ids
        admin = {p["id"]: p for p in client.get("/api/admin/payments").json()}
        assert admin[old.id]["test"] is True and admin[real.id]["test"] is False
    finally:
        sg.set_override(saved_override)
        if saved_key:
            set_secret(db, "STRIPE_SECRET_KEY", saved_key)
        else:
            delete_secret(db, "STRIPE_SECRET_KEY")
        from app.services.app_settings import update_setting
        update_setting(db, "billing", {"stripe_ids_mode": None})
        db.query(Payment).filter(Payment.id.in_([old.id, real.id])).delete()
        db.commit()
        db.close()
