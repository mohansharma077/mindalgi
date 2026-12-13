"""In-memory Stripe for end-to-end billing tests.

It implements the Gateway methods the app calls and simulates what Stripe does next (subscriptions, invoices,
renewals, schedules, failures, refunds), delivering each event to the app's real webhook endpoint with a
real Stripe-style HMAC signature, so signature verification and idempotency are exercised too.
Object shapes follow the current API: billing periods live on subscription items, an invoice's subscription
is under parent.subscription_details.
"""
from __future__ import annotations

import calendar
import hashlib
import hmac
import itertools
import json
import time
from datetime import datetime, timezone

from app.models import utcnow

WEBHOOK_SECRET = "whsec_test_viralmind"
_ids = itertools.count(1)


def _id(prefix: str) -> str:
    return f"{prefix}_{next(_ids):06d}"


def now_ts() -> int:
    return int(utcnow().replace(tzinfo=timezone.utc).timestamp())


def add_interval(ts: int, interval: str) -> int:
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    months = 12 if interval == "year" else 1
    m = dt.month - 1 + months
    y, m = dt.year + m // 12, m % 12 + 1
    return int(dt.replace(year=y, month=m, day=min(dt.day, calendar.monthrange(y, m)[1])).timestamp())


class FakeStripe:
    def __init__(self, client):
        self.client = client  # TestClient used to deliver webhooks
        self.customers, self.products, self.prices, self.sessions = {}, {}, {}, {}
        self.subs, self.invoices, self.schedules = {}, {}, {}
        self.card_ok = True
        self.delivered: list[dict] = []
        self.queue: list[tuple[dict, bool]] = []  # events wait here, like Stripe's async delivery
        self.live = False

    # ---------------------------------------------------------------- delivery
    def emit(self, etype: str, obj: dict, *, deliver_twice: bool = False) -> dict:
        event = {"id": _id("evt"), "object": "event", "type": etype, "created": now_ts(),
                 "data": {"object": json.loads(json.dumps(obj))}}
        self.queue.append((event, deliver_twice))
        return event

    def flush(self) -> list[dict]:
        """Deliver queued events to the webhook endpoint (signed), in order."""
        sent = []
        while self.queue:
            event, twice = self.queue.pop(0)
            for _ in range(2 if twice else 1):
                r = self.post(event)
                assert r.status_code == 200, (event["type"], r.status_code, r.text)
            self.delivered.append(event)
            sent.append(event)
        return sent

    def post(self, event: dict, secret: str = WEBHOOK_SECRET):
        payload = json.dumps(event)
        t = int(time.time())
        sig = hmac.new(secret.encode(), f"{t}.{payload}".encode(), hashlib.sha256).hexdigest()
        return self.client.post("/api/billing/webhook", content=payload,
                                headers={"stripe-signature": f"t={t},v1={sig}", "content-type": "application/json"})

    # ---------------------------------------------------------------- Gateway API
    def create_customer(self, params):
        c = {"id": _id("cus"), "object": "customer", **params}
        self.customers[c["id"]] = c
        return c

    def create_product(self, params):
        p = {"id": _id("prod"), "object": "product", "active": True, **params}
        self.products[p["id"]] = p
        return p

    def update_product(self, pid, params):
        self.products[pid].update(params)
        return self.products[pid]

    def create_price(self, params):
        for p in self.prices.values():  # transfer_lookup_key
            if p.get("lookup_key") == params.get("lookup_key"):
                p["lookup_key"] = None
        p = {"id": _id("price"), "object": "price", "active": True, **params}
        self.prices[p["id"]] = p
        return p

    def update_price(self, pid, params):
        self.prices[pid].update(params)
        return self.prices[pid]

    def create_portal_configuration(self, params):
        self.portal_config = {"id": _id("bpc"), **params}
        return self.portal_config

    def update_portal_configuration(self, cid, params):
        self.portal_config.update(params)
        return self.portal_config

    def create_portal(self, params):
        return {"id": _id("bps"), "url": f"https://billing.stripe.test/session/{params['customer']}"}

    def create_checkout(self, params):
        assert params["customer"] in self.customers
        for li in params["line_items"]:
            assert self.prices[li["price"]]["active"], "checkout with an archived price"
        s = {"id": _id("cs"), "object": "checkout.session", "url": "https://checkout.stripe.test/c/pay",
             "status": "open", "payment_status": "unpaid", "subscription": None, "payment_intent": None,
             "amount_total": sum(self.prices[li["price"]]["unit_amount"] for li in params["line_items"]),
             "currency": "gbp", **params}
        self.sessions[s["id"]] = s
        return s

    def retrieve_checkout(self, sid):
        return self.sessions[sid]

    def retrieve_subscription(self, sid):
        return json.loads(json.dumps(self.subs[sid]))

    def retrieve_invoice(self, iid):
        return self.invoices[iid]

    def update_subscription(self, sid, params):
        sub = self.subs[sid]
        if "cancel_at_period_end" in params:
            sub["cancel_at_period_end"] = params["cancel_at_period_end"]
        if "items" in params:
            assert not sub.get("schedule"), "Stripe refuses item updates while a schedule is attached"
            new_price = self.prices[params["items"][0]["price"]]
            old_price = sub["items"]["data"][0]["price"]
            if params.get("payment_behavior") == "pending_if_incomplete" and not self.card_ok:
                inv = self._invoice(sub, "subscription_update", new_price["unit_amount"], paid=False)
                sub["pending_update"] = {"subscription_items": params["items"]}
                sub["latest_invoice"] = inv["id"]
                return json.loads(json.dumps(sub))
            item = sub["items"]["data"][0]
            item["price"] = new_price
            if new_price["recurring"]["interval"] != old_price["recurring"]["interval"]:
                item["current_period_start"] = now_ts()  # interval change resets the billing anchor
                item["current_period_end"] = add_interval(now_ts(), new_price["recurring"]["interval"])
            if params.get("metadata"):
                sub["metadata"].update(params["metadata"])
            if params.get("proration_behavior") == "always_invoice":
                inv = self._invoice(sub, "subscription_update", new_price["unit_amount"] - old_price["unit_amount"] // 2)
                self.emit("customer.subscription.updated", sub)
                self.emit("invoice.paid", inv)
                return json.loads(json.dumps(sub))
        self.emit("customer.subscription.updated", sub)
        return json.loads(json.dumps(sub))

    def create_schedule(self, params):
        sub = self.subs[params["from_subscription"]]
        item = sub["items"]["data"][0]
        sch = {"id": _id("sub_sched"), "object": "subscription_schedule", "subscription": sub["id"],
               "end_behavior": "release",
               "phases": [{"start_date": item["current_period_start"], "end_date": item["current_period_end"],
                           "items": [{"price": item["price"]["id"]}]}]}
        self.schedules[sch["id"]] = sch
        sub["schedule"] = sch["id"]
        return sch

    def retrieve_schedule(self, sid):
        return self.schedules[sid]

    def update_schedule(self, sid, params):
        self.schedules[sid].update(params)
        return self.schedules[sid]

    def release_schedule(self, sid):
        sch = self.schedules.pop(sid)
        self.subs[sch["subscription"]]["schedule"] = None
        return sch

    # ---------------------------------------------------------------- what Stripe does on its own
    def _invoice(self, sub, reason, amount, paid=True):
        item = sub["items"]["data"][0]
        inv = {"id": _id("in"), "object": "invoice", "customer": sub["customer"], "billing_reason": reason,
               "status": "paid" if paid else "open", "amount_paid": amount if paid else 0, "amount_due": amount,
               "currency": "gbp", "hosted_invoice_url": "https://invoice.stripe.test/i/1",
               "parent": {"type": "subscription_details", "subscription_details": {"subscription": sub["id"]}},
               "lines": {"data": [{"pricing": {"price_details": {"price": item["price"]["id"]}},
                                   "period": {"start": item["current_period_start"],
                                              "end": item["current_period_end"]}}]},
               "payments": {"data": [{"payment": {"type": "payment_intent", "payment_intent": _id("pi")}}]},
               "next_payment_attempt": now_ts() + 3 * 86400 if not paid else None}
        self.invoices[inv["id"]] = inv
        return inv

    def complete_checkout(self, session_id: str, *, deliver_twice: bool = False) -> dict:
        s = self.sessions[session_id]
        s["status"], s["payment_status"] = "complete", "paid"
        if s["mode"] == "subscription":
            price = self.prices[s["line_items"][0]["price"]]
            start = now_ts()
            sub = {"id": _id("sub"), "object": "subscription", "customer": s["customer"], "status": "active",
                   "cancel_at_period_end": False, "canceled_at": None, "schedule": None, "pending_update": None,
                   "metadata": dict(s["subscription_data"]["metadata"]),
                   "items": {"data": [{"id": _id("si"), "price": price, "current_period_start": start,
                                       "current_period_end": add_interval(start, price["recurring"]["interval"])}]}}
            self.subs[sub["id"]] = sub
            s["subscription"] = sub["id"]
            inv = self._invoice(sub, "subscription_create", price["unit_amount"])
            self.emit("checkout.session.completed", s, deliver_twice=deliver_twice)
            self.emit("customer.subscription.created", sub)
            self.emit("invoice.paid", inv, deliver_twice=deliver_twice)
        else:
            s["payment_intent"] = _id("pi")
            self.emit("checkout.session.completed", s, deliver_twice=deliver_twice)
        self.flush()
        return s

    def renew(self, sid: str, *, paid: bool = True) -> dict:
        """The billing period ends: apply any scheduled phase, then invoice the next period."""
        sub = self.subs[sid]
        item = sub["items"]["data"][0]
        if sub["cancel_at_period_end"]:
            sub["status"], sub["canceled_at"] = "canceled", now_ts()
            self.emit("customer.subscription.deleted", sub)
            self.flush()
            return sub
        if sub.get("schedule"):
            sch = self.schedules[sub["schedule"]]
            if len(sch["phases"]) > 1:
                item["price"] = self.prices[sch["phases"][1]["items"][0]["price"]]
            self.release_schedule(sch["id"])
        item["current_period_start"] = item["current_period_end"]
        item["current_period_end"] = add_interval(item["current_period_start"], item["price"]["recurring"]["interval"])
        inv = self._invoice(sub, "subscription_cycle", item["price"]["unit_amount"], paid=paid)
        if paid:
            sub["status"] = "active"
            self.emit("customer.subscription.updated", sub)
            self.emit("invoice.paid", inv)
        else:
            sub["status"] = "past_due"
            self.emit("invoice.payment_failed", inv)
            self.emit("customer.subscription.updated", sub)
        self.flush()
        return sub

    def retry_payment(self, sid: str, *, paid: bool) -> None:
        sub = self.subs[sid]
        inv = next(i for i in reversed(list(self.invoices.values()))
                   if i["parent"]["subscription_details"]["subscription"] == sid)
        if paid:
            inv.update(status="paid", amount_paid=inv["amount_due"])
            sub["status"] = "active"
            self.emit("invoice.paid", inv)
            self.emit("customer.subscription.updated", sub)
        else:  # Stripe gives up after the final retry (Billing settings: cancel the subscription)
            sub["status"], sub["canceled_at"] = "canceled", now_ts()
            self.emit("customer.subscription.deleted", sub)
        self.flush()

    def refund_checkout(self, session_id: str, amount: int) -> None:
        s = self.sessions[session_id]
        self.emit("charge.refunded", {"id": _id("ch"), "object": "charge", "payment_intent": s["payment_intent"],
                                      "amount": s["amount_total"], "amount_refunded": amount})
        self.flush()
