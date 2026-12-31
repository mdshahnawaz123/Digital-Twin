"""A stand-in for Paddle Billing: customers, checkouts and subscriptions as its documentation describes them. Nothing reaches Paddle."""
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx

HOST = "sandbox-api.paddle.com"


def iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class Paddle:
    def __init__(self, checkout="https://pay.example.com/checkout?_ptxn=txn_1"):
        self.calls, self.down, self.fail = [], False, set()        # fail: parts of an address that answer 500
        self.customers, self.txns, self.subs, self.checkout = {}, {}, {}, checkout

    # ---------------------------------------------------------------- what the person does on Paddle's pages
    def pay(self, txn=None, days=30):
        """The form is paid: the checkout is completed and a subscription runs. Gives the subscription."""
        t = self.txns[txn or list(self.txns)[-1]]
        assert t["status"] in ("draft", "ready"), "Paddle takes no payment for a checkout that is " + t["status"]
        sid = f"sub_{len(self.subs) + 1}"
        t.update(status="completed", subscription_id=sid)
        now = datetime.now(timezone.utc)
        self.subs[sid] = {"id": sid, "status": "active", "customer_id": t["customer_id"], "custom_data": t["custom_data"], "scheduled_change": None, "canceled_at": None,
                          "current_billing_period": {"starts_at": iso(now), "ends_at": iso(now + timedelta(days=days))}, "updated_at": iso(now)}
        return self.subs[sid]

    def change(self, sid, **kw):
        self.subs[sid].update(kw, updated_at=iso(datetime.now(timezone.utc)))
        return self.subs[sid]

    def cancel_at_end(self, sid):
        return self.change(sid, scheduled_change={"action": "cancel", "effective_at": self.subs[sid]["current_billing_period"]["ends_at"], "resume_at": None})

    def end(self, sid):
        return self.change(sid, status="canceled", scheduled_change=None, current_billing_period=None, canceled_at=iso(datetime.now(timezone.utc)))

    def charged(self):
        """The subscriptions Paddle would charge again."""
        return [s["id"] for s in self.subs.values() if s["status"] in ("active", "trialing", "past_due") and not s["scheduled_change"]]

    # ---------------------------------------------------------------- its API
    def handler(self, request):
        u = urlsplit(str(request.url))
        body = json.loads(request.content or b"{}")
        self.calls.append((request.method, str(request.url), body, request.headers.get("authorization")))
        if self.down:
            raise httpx.ConnectError("no answer", request=request)
        if any(f in u.path for f in self.fail):
            return httpx.Response(500, json={"error": {"code": "internal_error"}})
        p, ok = u.path.strip("/").split("/"), lambda d, c=200: httpx.Response(c, json={"data": d})
        missing = httpx.Response(404, json={"error": {"code": "not_found"}})
        if request.method == "POST" and p == ["customers"]:
            old = next((c for c in self.customers.values() if c["email"] == body["email"]), None)
            if old:
                return httpx.Response(409, json={"error": {"code": "customer_already_exists", "detail": f"customer email conflicts with customer of id {old['id']}"}})
            c = {"id": f"ctm_test{len(self.customers) + 1}", "email": body["email"]}
            self.customers[c["id"]] = c
            return ok(c, 201)
        if request.method == "POST" and p == ["transactions"]:
            t = {"id": f"txn_{len(self.txns) + 1}", "status": "ready", "customer_id": body.get("customer_id"), "custom_data": body["custom_data"], "items": body["items"], "subscription_id": None}
            t["checkout"] = {"url": self.checkout if t["id"] == "txn_1" else f"https://pay.example.com/checkout?_ptxn={t['id']}"}
            self.txns[t["id"]] = t
            return ok(t, 201)
        if p[0] == "transactions" and len(p) == 2:
            t = self.txns.get(p[1])
            if t is None:
                return missing
            if request.method == "PATCH":
                if t["status"] not in ("draft", "ready"):
                    return httpx.Response(400, json={"error": {"code": "transaction_immutable"}})
                t.update(body)
            return ok(t)
        if request.method == "GET" and p == ["subscriptions"]:
            q = parse_qs(u.query)
            want = q.get("status", [""])[0].split(",")
            return ok([s for s in self.subs.values() if s["customer_id"] == q["customer_id"][0] and s["status"] in want])
        if p[0] == "subscriptions" and len(p) >= 2:
            s = self.subs.get(p[1])
            if s is None:
                return missing
            if request.method == "POST" and p[2:] == ["cancel"]:
                self.end(s["id"]) if body.get("effective_from") == "immediately" else self.cancel_at_end(s["id"])
            return ok(s)
        if "portal-sessions" in p:
            return ok({"urls": {"general": {"overview": "https://portal.example.com/x?token=t"},
                                "subscriptions": [{"id": i, "update_subscription_payment_method": f"https://portal.example.com/card/{i}"} for i in body.get("subscription_ids", [])]}}, 201)
        return missing
