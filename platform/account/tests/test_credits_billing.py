import hashlib
import hmac
import json
import time
import uuid
from datetime import datetime, timedelta, timezone

from tests.conftest import ACCOUNT, internal, sign_in


def use(c, tok, action="generate_layouts", rid=None, app="spacio"):
    return internal(c, "/internal/usage", {"token": tok, "app": app, "action": action, "request_id": rid or uuid.uuid4().hex})


def signed(body, secret="pdl_ntfset_test"):
    raw = json.dumps(body).encode()
    ts = str(int(time.time()))
    return raw, {"Paddle-Signature": f"ts={ts};h1=" + hmac.new(secret.encode(), ts.encode() + b":" + raw, hashlib.sha256).hexdigest(), "Content-Type": "application/json"}


def ev(etype, data, occurred="2026-12-08T10:00:00Z"):
    return {"event_id": "evt_" + uuid.uuid4().hex, "event_type": etype, "occurred_at": occurred, "data": data}


def test_heavy_action_costs_one_and_retry_is_free(client, fake):
    _, tok = sign_in(client, fake)
    rid = uuid.uuid4().hex
    assert use(client, tok, rid=rid).json()["credits"] == 499
    r = use(client, tok, rid=rid)
    assert r.json()["repeat"] and r.json()["credits"] == 499
    assert use(client, tok, app="twin", action="ifc_import").json()["credits"] == 498
    led = client.get("/api/ledger").json()
    assert led[0]["app"] == "twin" and led[0]["action"] == "ifc_import" and led[-1]["reason"] == "free_grant"


def test_out_of_credits_then_subscribe(make_client, fake):
    with make_client(free_credits=2) as c:
        _, tok = sign_in(c, fake)
        assert [use(c, tok).status_code for _ in range(2)] == [200, 200]
        r = use(c, tok)
        assert r.status_code == 402 and r.json()["subscribe_url"] == ACCOUNT + "/pricing" and "Subscribe" in r.json()["message"]
        # subscribe: the page sends the browser to Paddle's checkout
        r = c.get("/billing/subscribe", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == fake.paddle_checkout
        txn = [x for x in fake.paddle_calls if x[1].endswith("/transactions")][0]
        uid = txn[2]["custom_data"]["user_id"]
        raw, h = signed(ev("subscription.created", {"id": "sub_1", "status": "active", "customer_id": "ctm_test1", "custom_data": {"user_id": uid},
                                                    "current_billing_period": {"ends_at": "2099-01-01T00:00:00Z"}}))
        assert c.post("/webhooks/paddle", content=raw, headers=h).json()["result"] == "subscription active"
        r = use(c, tok)
        assert r.status_code == 200 and r.json()["charged"] is False and r.json()["plan"] == "subscription"
        assert "Subscription active" in c.get("/").text
        assert c.get("/billing/portal", follow_redirects=False).headers["location"].startswith("https://portal.example.com/")
        # cancelled for good: back to no access
        ended = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        raw, h = signed(ev("subscription.canceled", {"id": "sub_1", "status": "canceled", "customer_id": "ctm_test1", "canceled_at": ended}, "2099-02-01T00:00:00Z"))
        c.post("/webhooks/paddle", content=raw, headers=h)
        assert use(c, tok).status_code == 402


def test_webhook_signature_and_duplicates(client, fake):
    sign_in(client, fake)
    e = ev("subscription.created", {"id": "sub_1", "status": "active", "customer_id": "ctm_unknown"})
    raw, h = signed(e, secret="wrong")
    assert client.post("/webhooks/paddle", content=raw, headers=h).status_code == 401
    raw, h = signed(e)
    assert client.post("/webhooks/paddle", content=raw, headers=h).json()["result"] == "unmatched"
    raw, h = signed(e)
    assert client.post("/webhooks/paddle", content=raw, headers=h).json()["result"] == "unmatched", "not noted as done: it can be sent again when the account is known"
    e["data"]["custom_data"] = {"user_id": client.get("/api/me").json()["user"]["id"]}
    assert [client.post("/webhooks/paddle", content=r, headers=k).json()["result"] for r, k in (signed(e), signed(e))] == ["subscription active", "duplicate"]


def test_usage_input_checked(client, fake):
    _, tok = sign_in(client, fake)
    assert internal(client, "/internal/usage", {"token": tok, "app": "Spacio!", "action": "x", "request_id": "abcdefgh12"}).status_code == 400
    assert internal(client, "/internal/usage", {"token": tok, "app": "spacio", "action": "x;rm", "request_id": "abcdefgh12"}).status_code == 400
    assert internal(client, "/internal/usage", {"token": "x" * 30, "app": "spacio", "action": "x", "request_id": "abcdefgh12"}).status_code == 401


def test_payments_not_configured(make_client, fake):
    with make_client(paddle_api_key=None, paddle_price_id=None) as c:
        sign_in(c, fake)
        assert c.get("/billing/subscribe").status_code == 503
        assert "Subscribe monthly" not in c.get("/").text


def test_admin(client, fake):
    sign_in(client, fake, "google", {"sub": "o", "email": "owner@example.com", "email_verified": True})
    owner_cookies = dict(client.cookies)
    client.cookies.clear()
    _, utok = sign_in(client, fake, "google", {"sub": "u", "email": "user@example.com", "email_verified": True})
    assert client.get("/admin/users").status_code == 403
    client.cookies.clear()
    for k, v in owner_cookies.items():
        client.cookies.set(k, v)
    rows = client.get("/admin/users", params={"q": "user@"}).json()
    uid = rows[0]["id"]
    assert client.post(f"/admin/users/{uid}/credits", json={"delta": 100, "note": "Course"}, headers={"Origin": ACCOUNT}).json()["credits"] == 600
    assert client.post(f"/admin/users/{uid}/credits", json={"delta": 1, "note": "x y z"}, headers={"Origin": "https://evil.net"}).status_code == 403
    assert client.post(f"/admin/users/{uid}/disabled", json={"disabled": True}, headers={"Origin": ACCOUNT}).json()["disabled"]
    assert internal(client, "/internal/session", {"token": utok}).status_code == 401


def test_large_requests_are_refused_before_they_are_held(client):
    big = b"x" * (1024 * 1024 + 1)
    assert client.post("/webhooks/paddle", content=big).status_code == 413
    assert client.post("/webhooks/paddle", content=(big[:300000] for _ in range(5))).status_code == 413, "also without a stated length"
    assert client.post("/internal/session", content=big).status_code == 413
    assert client.get("/", headers={"Range": "bytes=" + "0-1," * 100}).status_code == 416


def test_odd_signature_is_refused_and_an_old_subscription_cannot_end_the_current_one(client, fake):
    _, tok = sign_in(client, fake)
    uid = internal(client, "/internal/session", {"token": tok}).json()["user"]["id"]
    raw, h = signed(ev("transaction.completed", {"id": "txn_1"}))
    assert client.post("/webhooks/paddle", content=raw, headers={"paddle-signature": (next(v for k, v in h.items() if k.lower() == "paddle-signature") + "é").encode("latin-1")}).status_code == 401

    def send(etype, sub, st, at):
        raw, h = signed(ev(etype, {"id": sub, "status": st, "customer_id": "ctm_t", "custom_data": {"user_id": uid}}, at))
        return client.post("/webhooks/paddle", content=raw, headers=h).json()["result"]
    assert send("subscription.created", "sub_new", "active", "2099-01-01T00:00:00Z") == "subscription active"
    assert send("subscription.canceled", "sub_old", "canceled", "2099-01-02T00:00:00Z").startswith("ignored")
    assert internal(client, "/internal/session", {"token": tok}).json()["subscription"]["active"]
