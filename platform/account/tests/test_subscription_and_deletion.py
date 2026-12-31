"""Phase 6: every state of a subscription is said; no payment is lost or taken twice; an account that is deleted can never be charged
again and leaves nothing of the person behind; free credits are given once. Paddle and the apps are stand-ins."""
import re
import sqlite3
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.db import Base, make_engine
from app.main import create_app
from tests.conftest import ACCOUNT, internal, make_settings, sign_in
from tests.paddle_stand_in import iso
from tests.test_credits_billing import ev, signed, use

APPS = ("http://spacio:8080", "http://twin:8000")
YEARLY = dict(paddle_price_id_yearly="pri_yearly", plan_price="10", plan_price_yearly="100", plan_currency="USD")
ANA = {"sub": "g-ana-4711", "email": "ana.private@example.com", "email_verified": True, "name": "Ana Private"}


@pytest.fixture
def box(fake, tmp_path):
    """The service on a database file, so that a test can read every byte of it."""
    path = tmp_path / "account.db"

    def start(**kw):
        http = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
        return TestClient(create_app(make_settings(database_url=f"sqlite:///{path}", app_internal_urls=APPS, **kw), http=http), base_url=ACCOUNT)
    start.path = path
    return start


def tell(c, etype, sub, when=None, **kw):
    raw, h = signed({**ev(etype, sub, when or sub.get("updated_at") or iso(datetime.now(timezone.utc))), **kw})
    return c.post("/webhooks/paddle", content=raw, headers=h)


def me(c):
    return c.get("/api/me").json()


def words(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"<style>.*?</style>", "", html, flags=re.S)))


def subscribe(c, fake, plan="monthly"):
    r = c.get(f"/billing/subscribe?plan={plan}", follow_redirects=False)
    assert r.status_code == 303, r.text
    sub = fake.paddle.pay()
    assert tell(c, "subscription.created", sub).json()["result"] == "subscription active"
    return sub


def erase(c, word="DELETE"):
    return c.post("/account/delete", data={"csrf": re.search(r'name="csrf" value="([0-9a-f]+)"', c.get("/").text + c.get("/account/delete").text).group(1), "confirm": word})


# ------------------------------------------------------------------ what is said
def test_each_state_is_said_on_the_account_page_and_given_to_the_apps(box, fake):
    with box(free_credits=3) as c:
        _, tok = sign_in(c, fake)
        state = lambda: internal(c, "/internal/session", {"token": tok}).json()["subscription"]
        assert state()["state"] == "none" and state()["live"] is False
        sub = subscribe(c, fake)
        assert state()["state"] == "active" and "Payment failed" not in c.get("/").text
        tell(c, "subscription.updated", fake.paddle.cancel_at_end(sub["id"]))
        st, page = state(), words(c.get("/").text)
        assert (st["state"], st["active"], st["live"]) == ("ending", True, True) and st["ends_at"][:10] == sub["current_billing_period"]["ends_at"][:10]
        assert "Subscription ends on" in page and "nothing more is charged" in page and "Subscribe monthly" not in page
        tell(c, "subscription.updated", fake.paddle.change(sub["id"], scheduled_change=None))
        assert state()["state"] == "active", "the cancellation was taken back"
        tell(c, "subscription.past_due", fake.paddle.change(sub["id"], status="past_due"))
        page = c.get("/")
        assert state()["state"] == "past_due" and "Payment failed" in page.text and "/billing/portal?to=card" in page.text and "Subscribe monthly" not in page.text
        assert c.get("/billing/portal?to=card", follow_redirects=False).headers["location"] == f"https://portal.example.com/card/{sub['id']}"
        assert "Subscribe to Pro" not in words(c.get("/pricing").text) or "Payment failed" in words(c.get("/pricing").text)
        # the paid time is over and the payment still failed: the credits count, and there is still no second subscription
        over = {"starts_at": iso(datetime.now(timezone.utc) - timedelta(days=31)), "ends_at": iso(datetime.now(timezone.utc) - timedelta(days=1))}
        tell(c, "subscription.updated", fake.paddle.change(sub["id"], current_billing_period=over))
        assert state()["active"] is False and use(c, tok).json()["charged"] is True and "does not cover the apps at the moment" in words(c.get("/").text)
        r = c.get("/billing/subscribe", follow_redirects=False)
        assert r.status_code == 409 and "You already have a subscription" in r.text and len(fake.paddle.txns) == 1
        tell(c, "subscription.paused", fake.paddle.change(sub["id"], status="paused"))
        assert state()["state"] == "paused" and "Subscription paused" in c.get("/").text
        tell(c, "subscription.canceled", fake.paddle.end(sub["id"]))
        assert state()["state"] == "ended" and state()["live"] is False and "Subscription ended on" in c.get("/").text and "Subscribe monthly" in c.get("/").text


# ------------------------------------------------------------------ no payment lost, none twice
def test_pressing_subscribe_twice_can_never_be_paid_twice(box, fake):
    with box(**YEARLY) as c:
        sign_in(c, fake)
        a = c.get("/billing/subscribe", follow_redirects=False).headers["location"]
        assert c.get("/billing/subscribe", follow_redirects=False).headers["location"] == a and len(fake.paddle.txns) == 1, "the same checkout"
        assert "Checkout not finished" in c.get("/").text
        b = c.get("/billing/subscribe?plan=yearly", follow_redirects=False).headers["location"]
        assert b != a and [t["status"] for t in fake.paddle.txns.values()] == ["canceled", "ready"], "the first one can no longer be paid"
        sub = fake.paddle.pay("txn_2")
        # paid, and the message of Paddle has not come yet: pressing again opens nothing new and finds the subscription
        r = c.get("/billing/subscribe", follow_redirects=False)
        assert r.headers["location"] == "/" and len(fake.paddle.txns) == 2
        assert "Your subscription is active" in c.get("/billing/done").text and me(c)["subscription"]["state"] == "active"
        assert tell(c, "subscription.created", sub).json()["result"] == "subscription active", "the late message changes nothing"
        assert me(c)["credits"] == 500


def test_a_payment_whose_messages_are_lost_is_found(box, fake):
    with box() as c:
        sign_in(c, fake)
        c.get("/billing/subscribe", follow_redirects=False)
        fake.paddle.pay()
        assert me(c)["subscription"]["active"] is False
        assert "Unlimited" in c.get("/").text and me(c)["subscription"]["active"] is True
    # only the payment message comes: the subscription is looked up
    with box() as c:
        c.cookies.clear()
        sign_in(c, fake, "google", {"sub": "g-ben", "email": "ben@example.com", "email_verified": True, "name": "Ben"})
        c.get("/billing/subscribe", follow_redirects=False)
        sub = fake.paddle.pay()
        r = tell(c, "transaction.completed", {"id": list(fake.paddle.txns)[-1], "status": "completed", "customer_id": sub["customer_id"], "custom_data": sub["custom_data"], "subscription_id": sub["id"]})
        assert r.json()["result"] == f"paid: {sub['id']}" and me(c)["subscription"]["active"] is True
        # a subscription Paddle knows of and we do not (all messages lost, nothing noted here) stops a second checkout
    con = sqlite3.connect(box.path)
    con.execute("UPDATE users SET sub_id=NULL, sub_status='none', sub_period_end=NULL, sub_event_at=NULL, checkout_txn=NULL")
    con.commit()
    con.close()
    with box() as c:
        c.cookies.clear()
        sign_in(c, fake, "google", {"sub": "g-ben", "email": "ben@example.com", "email_verified": True, "name": "Ben"})
        n = len(fake.paddle.txns)
        c.get("/billing/subscribe", follow_redirects=False)
        assert len(fake.paddle.txns) == n and me(c)["subscription"]["active"] is True


def test_the_page_after_paying_says_only_what_is_known(box, fake):
    with box() as c:
        assert c.get("/billing/done", follow_redirects=False).status_code == 303
        sign_in(c, fake)
        t = c.get("/billing/done")
        assert "No payment found" in t.text and "refresh" not in t.headers
        c.get("/billing/subscribe", follow_redirects=False)
        t = c.get("/billing/done")
        assert "Waiting for Paddle" in t.text and t.headers["refresh"] == "5; url=/billing/done?n=1" and "Thank you" not in t.text
        t = c.get("/billing/done?n=24")
        assert "Not confirmed yet" in t.text and "refresh" not in t.headers and "If you did not pay, nothing was charged" in t.text


def test_paddle_out_of_reach_is_said_in_words(box, fake):
    with box() as c:
        sign_in(c, fake)
        fake.paddle.down = True
        r = c.get("/billing/subscribe", follow_redirects=False)
        assert r.status_code == 503 and "does not answer" in r.text and "Nothing was charged" in r.text
        fake.paddle.down = False
        subscribe(c, fake)
        fake.paddle.down = True
        r = c.get("/billing/portal", follow_redirects=False)
        assert r.status_code == 503 and "cannot be opened now" in r.text


def test_messages_twice_out_of_order_and_after_a_fault(box, fake, monkeypatch):
    with box(free_credits=5) as c:
        _, tok = sign_in(c, fake)
        c.get("/billing/subscribe", follow_redirects=False)
        sub = dict(fake.paddle.pay())
        e = ev("subscription.created", sub, "2027-01-01T10:00:00Z")
        send = lambda x: c.post("/webhooks/paddle", content=signed(x)[0], headers=signed(x)[1])
        # a fault while it is worked on: nothing is noted, so the repeat of Paddle is worked on in full
        from app import billing
        real = billing.apply_subscription
        monkeypatch.setattr(billing, "apply_subscription", lambda *a: (_ for _ in ()).throw(RuntimeError("fault")))
        with pytest.raises(RuntimeError):
            send(e)
        monkeypatch.setattr(billing, "apply_subscription", real)
        assert me(c)["subscription"]["active"] is False
        assert [send(e).json()["result"] for _ in range(3)] == ["subscription active", "duplicate", "duplicate"]
        assert me(c)["credits"] == 5 and len(c.get("/api/ledger").json()) == 1, "no message of Paddle adds credits"
        late = {**sub, "status": "canceled", "canceled_at": "2026-12-01T10:00:00Z"}
        assert send(ev("subscription.canceled", late, "2026-12-01T10:00:00Z")).json()["result"] == "stale"
        assert me(c)["subscription"]["active"] is True


def test_one_request_one_charge_across_a_subscription(box, fake):
    with box(free_credits=5) as c:
        _, tok = sign_in(c, fake)
        assert use(c, tok, rid="request-number-1").json()["credits"] == 4
        sub = subscribe(c, fake)
        assert use(c, tok, rid="request-number-1").json()["repeat"] and use(c, tok, rid="request-number-2").json()["charged"] is False
        tell(c, "subscription.canceled", fake.paddle.end(sub["id"]))
        for rid in ("request-number-1", "request-number-2"):
            r = use(c, tok, rid=rid).json()
            assert r["repeat"] and r["credits"] == 4, "asked again after the end of the subscription: not charged for the same work"


# ------------------------------------------------------------------ deleting
def test_no_deletion_while_paddle_could_charge(box, fake):
    with box() as c:
        sign_in(c, fake)
        sub = subscribe(c, fake)
        calls = lambda: [x for x in fake.paddle.calls if x[0] == "DELETE-USER"]
        for change, says in ((dict(status="active"), "Cancel the subscription first"), (dict(status="past_due"), "Cancel the subscription first"), (dict(status="paused"), "Cancel the subscription first"),
                             (dict(status="active", scheduled_change={"action": "cancel", "effective_at": "2099-02-01T00:00:00Z"}), "it ends on 1 February 2099")):
            fake.paddle.change(sub["id"], **change)          # our side has not heard of it: Paddle is asked
            page, r = c.get("/account/delete"), erase(c)
            assert page.status_code == r.status_code == 409 and says in words(r.text), change
        assert not calls() and me(c)["user"]["email"] == "ana@example.com"
        fake.paddle.down = True
        r = erase(c)
        assert r.status_code == 503 and "could not be checked" in r.text and not calls()
        fake.paddle.down = False
        fake.paddle.end(sub["id"])                           # its last day has come; the message is not here yet
        assert erase(c).status_code == 200 and len(calls()) == 2 and not fake.paddle.charged()


def test_a_subscription_we_never_heard_of_also_blocks_it(box, fake):
    with box() as c:
        sign_in(c, fake)
        c.get("/billing/subscribe", follow_redirects=False)
        fake.paddle.pay()
        assert erase(c).status_code == 409 and me(c)["subscription"]["live"] is True


def test_an_open_checkout_is_ended_and_a_late_subscription_is_cancelled(box, fake):
    with box() as c:
        sign_in(c, fake)
        uid = me(c)["user"]["id"]
        c.get("/billing/subscribe", follow_redirects=False)
        assert erase(c).status_code == 200 and fake.paddle.txns["txn_1"]["status"] == "canceled"
        # should a subscription of the deleted account run all the same, it is cancelled as soon as Paddle says so
        fake.paddle.txns["txn_1"]["status"] = "ready"
        sub = fake.paddle.pay("txn_1")
        fake.paddle.fail = {"/cancel"}
        e = ev("subscription.created", sub)
        send = lambda: c.post("/webhooks/paddle", content=signed(e)[0], headers=signed(e)[1])
        assert send().status_code == 503 and fake.paddle.charged(), "an error, so that Paddle sends it again"
        fake.paddle.fail = set()
        assert send().json()["result"].startswith("closed") and not fake.paddle.charged()
        assert send().json()["result"] == "duplicate"
        # the same person comes back with the same address and the same customer at Paddle: the old subscription is not theirs
        c.cookies.clear()
        sign_in(c, fake)
        assert me(c)["user"]["id"] != uid
        c.get("/billing/subscribe", follow_redirects=False)
        assert tell(c, "subscription.updated", {**sub, "status": "canceled", "canceled_at": sub["updated_at"]}).json()["result"] == "ignored: deleted account"
        assert me(c)["subscription"]["state"] == "none"


def test_the_page_says_what_goes_and_needs_the_word(box, fake):
    fake.apps["summary"] = {"spacio.example.com": {"counts": {"projects": 3, "trash": 1, "links": 2, "replies": 1, "elsewhere": 1}, "shared": [{"name": "Tower <b>A</b>", "people": 2}], "download": "/api/account/copy.zip"},
                            "twin.example.com": {"counts": {"projects": 1, "models": 4, "links": 0}, "shared": [], "download": "/api/account/copy.zip"}}
    with box() as c:
        sign_in(c, fake)
        t = c.get("/account/delete").text
        w = words(t)
        for part in ("3 cloud projects", "1 project in the trash", "2 client links and 1 answer of clients", "Other people lose 1 project", "2 other people", "1 project of other people", "stays without your name",
                     "1 project with 4 models", "your 500 credits", "Free credits are given once", "Type DELETE to confirm", "cannot be undone"):
            assert part in w, part
        assert "Tower &lt;b&gt;A&lt;/b&gt;" in t and t.count("Download a copy (ZIP)") == 2 and 'href="https://spacio.example.com/api/account/copy.zip"' in t
        for wrong in ("", "yes", "DELET"):
            assert erase(c, wrong).status_code == 400
        assert me(c)["user"]["name"] == "Ana" and not [x for x in fake.paddle.calls if x[0] == "DELETE-USER"]
        assert c.post("/account/delete", data={"csrf": "0" * 64, "confirm": "DELETE"}).status_code == 403


def test_an_app_that_does_not_answer(box, fake):
    with box() as c:
        _, tok = sign_in(c, fake)
        fake.apps["down"] = {"spacio.example.com", "twin.example.com"}
        r = erase(c)
        assert r.status_code == 503 and "nothing was deleted" in r.text and internal(c, "/internal/session", {"token": tok}).status_code == 200
        fake.apps["down"] = {"twin.example.com"}
        r = erase(c)
        assert r.status_code == 503 and "Your data in ArchiTwin Concept is deleted" in r.text and "ArchiTwin Hub gave no answer" in r.text
        # the apps let the person in no more, the account page leads back here, and it can be finished
        assert internal(c, "/internal/session", {"token": tok}).status_code == 401 and use(c, tok).status_code == 401
        assert c.get("/", follow_redirects=False).headers["location"] == "/account/delete" == c.get("/login?next=https://spacio.example.com/", follow_redirects=False).headers["location"]
        fake.apps["down"] = set()
        page = c.get("/account/delete").text
        assert "Deleting has begun and is not finished" in page
        csrf = re.search(r'name="csrf" value="([0-9a-f]+)"', page).group(1)
        assert c.post("/account/delete", data={"csrf": csrf, "confirm": "DELETE"}).status_code == 200


def test_nothing_of_the_person_stays_in_the_database(box, fake):
    with box(trust_proxy=True) as c:
        c.headers["x-forwarded-for"] = "203.0.113.77"
        c.headers["user-agent"] = "AnasBrowser/9"
        _, tok = sign_in(c, fake, "google", ANA)
        uid = me(c)["user"]["id"]
        use(c, tok, "export ifc")
        sub = subscribe(c, fake)
        tell(c, "subscription.canceled", fake.paddle.end(sub["id"]))
        assert erase(c).status_code == 200
        assert internal(c, "/internal/usage-by-user", {"user_id": uid, "app": "twin", "action": "ifc upload", "request_id": "late-request-1"}).status_code == 404
    con = sqlite3.connect(box.path)
    everything = {t: con.execute(f'SELECT * FROM "{t}"').fetchall() for t in Base.metadata.tables}
    text = repr(everything)
    for gone in ("ana.private", "Ana Private", "g-ana-4711", "203.0.113.77", "AnasBrowser", "export ifc"):
        assert gone not in text, gone
    assert [t for t, rows in everything.items() if uid in repr(rows)] == ["closed_accounts"]
    assert everything["closed_accounts"][0][:3] == (uid, "ctm_test1", sub["id"])
    for empty in ("users", "identities", "sessions", "ledger", "audit"):
        assert everything[empty] == [], empty
    assert len(everything["past_grants"]) == 1 and re.fullmatch(r"[0-9a-f]{64}", everything["past_grants"][0][0])


def test_free_credits_are_given_once_also_after_deleting(box, fake):
    with box() as c:
        for i in range(2):
            c.cookies.clear()                                 # another browser: the limit for one browser does not help here
            sign_in(c, fake, "google", ANA)
            assert me(c)["credits"] == (0 if i else 500)
            if i:
                assert "This sign-in had them with an account that was deleted since" in c.get("/").text
            assert erase(c).status_code == 200
        c.cookies.clear()
        sign_in(c, fake, "google", ANA)
        assert me(c)["credits"] == 0, "also the third time"
        c.cookies.clear()
        sign_in(c, fake, "google", {**ANA, "sub": "g-somebody-else", "email": "other@example.com"})
        assert me(c)["credits"] == 500


def test_a_database_of_the_version_before_gets_its_columns(tmp_path):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE users (id VARCHAR(32) PRIMARY KEY, email VARCHAR(320), name VARCHAR(200), created_at DATETIME, credits INTEGER, free_granted BOOLEAN, disabled BOOLEAN, "
                "paddle_customer_id VARCHAR(64), sub_id VARCHAR(64), sub_status VARCHAR(20), sub_period_end DATETIME, sub_event_at DATETIME)")
    con.execute("INSERT INTO users VALUES ('" + "a" * 32 + "', 'x@example.com', 'X', '2026-12-01 00:00:00', 7, 1, 0, NULL, NULL, 'none', NULL, NULL)")
    con.commit()
    con.close()
    for _ in range(2):                                        # the second start changes nothing
        make_engine(f"sqlite:///{path}").dispose()
    con = sqlite3.connect(path)
    assert {"sub_cancel_at", "checkout_txn", "deleting_at"} <= {r[1] for r in con.execute("PRAGMA table_info(users)")}
    assert con.execute("SELECT credits, email, sub_cancel_at FROM users").fetchall() == [(7, "x@example.com", None)]


def test_after_a_restore_closed_accounts_are_deleted_again(box, fake, capsys):
    """A backup of an app brings back what was deleted since: the closed accounts are asked for once more, and only those."""
    from app.delete_again import run
    with box() as c:
        sign_in(c, fake, "google", ANA)
        uid = me(c)["user"]["id"]
        assert erase(c).status_code == 200
        sign_in(c, fake, "google", {"sub": "g-2", "email": "ben@example.com", "email_verified": True, "name": "Ben"})
        asked, down = [], {"http://twin:8000"}

        def post(url, json, headers, timeout):
            asked.append((url, json["user_id"], headers["X-Service-Key"], headers.get("Host")))
            if any(url.startswith(d) for d in down):
                raise httpx.ConnectError("down")
            return httpx.Response(200, json={"ok": True})
        s = make_settings(app_internal_urls=APPS)
        engine = make_engine(f"sqlite:///{box.path}")
        assert run(s, engine, post) == 1 and "run it again" in capsys.readouterr().out
        down.clear()
        assert run(s, engine, post) == 0
        assert {a[1] for a in asked} == {uid} and len(asked) == 4 and all(a[2] == s.service_key for a in asked)
        assert asked[0][3] == "spacio.example.com"
