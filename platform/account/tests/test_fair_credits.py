"""Phase 3: one price table, a request is charged once, failed work costs nothing, and the apps read plans and prices from here."""
import re
import threading
import uuid
from pathlib import Path

import httpx
import pytest

from app import plans
from tests.conftest import ACCOUNT, SERVICE_KEY, internal, make_settings, sign_in


def use(c, tok, action="export ifc", rid=None, app="spacio"):
    return internal(c, "/internal/usage", {"token": tok, "app": app, "action": action, "request_id": rid or uuid.uuid4().hex})


def undo(c, uid, rid):
    return internal(c, "/internal/undo-usage", {"user_id": uid, "request_id": rid, "note": "test"})


def who(c, tok):
    return internal(c, "/internal/session", {"token": tok}).json()["user"]["id"]


def test_failed_work_gives_the_credit_back_once(client, fake):
    _, tok = sign_in(client, fake)
    uid, rid = who(client, tok), uuid.uuid4().hex
    assert use(client, tok, rid=rid).json()["credits"] == 499
    r = undo(client, uid, rid).json()
    assert (r["refunded"], r["credits"]) == (1, 500)
    r = undo(client, uid, rid).json()
    assert (r["refunded"], r["credits"]) == (0, 500)
    assert [(x["reason"], x["delta"], x["balance"]) for x in client.get("/api/ledger").json()[:2]] == [("refund", 1, 500), ("action", -1, 499)]


def test_a_request_that_was_given_back_cannot_be_used_again(client, fake):
    _, tok = sign_in(client, fake)
    uid, rid = who(client, tok), uuid.uuid4().hex
    use(client, tok, rid=rid)
    undo(client, uid, rid)
    r = use(client, tok, rid=rid)
    assert r.status_code == 409 and r.json()["allowed"] is False and r.json()["credits"] == 500


def test_undo_before_the_charge_arrives(client, fake):
    """The app gave up waiting and took its work back; the charge reaches us later."""
    _, tok = sign_in(client, fake)
    uid, rid = who(client, tok), uuid.uuid4().hex
    assert undo(client, uid, rid).json()["refunded"] == 0
    assert use(client, tok, rid=rid).status_code == 409
    assert internal(client, "/internal/session", {"token": tok}).json()["credits"] == 500
    assert all(x["reason"] != "void" for x in client.get("/api/ledger").json())


def test_a_request_id_belongs_to_one_action(client, fake):
    _, tok = sign_in(client, fake)
    rid = uuid.uuid4().hex
    use(client, tok, "export ifc", rid)
    r = use(client, tok, "export feasibility_report", rid)
    assert r.status_code == 409 and r.json()["charged"] is False and r.json()["credits"] == 499


def test_two_at_the_same_moment_cost_one(make_client, fake, tmp_path):
    with make_client(database_url=f"sqlite:///{tmp_path / 'a.db'}") as c:
        _, tok = sign_in(c, fake)
        rid, seen = uuid.uuid4().hex, []
        ts = [threading.Thread(target=lambda: seen.append(use(c, tok, rid=rid).status_code)) for _ in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert set(seen) == {200} and internal(c, "/internal/session", {"token": tok}).json()["credits"] == 499


def test_the_price_comes_from_the_table(client, fake, monkeypatch):
    _, tok = sign_in(client, fake)
    monkeypatch.setattr(plans, "ACTIONS", (("spacio", "export ifc", 3, "IFC model", "نموذج"),) + plans.ACTIONS)
    rid = uuid.uuid4().hex
    assert use(client, tok, rid=rid).json()["credits"] == 497
    assert undo(client, who(client, tok), rid).json()["credits"] == 500


def test_not_enough_for_the_price_takes_nothing(make_client, fake, monkeypatch):
    monkeypatch.setattr(plans, "ACTIONS", (("spacio", "export ifc", 3, "IFC model", "نموذج"),) + plans.ACTIONS)
    with make_client(free_credits=2) as c:
        _, tok = sign_in(c, fake)
        r = use(c, tok)
        assert r.status_code == 402 and r.json()["needed"] == 3 and r.json()["credits"] == 2


def test_the_new_doors_are_only_for_the_apps(client):
    for path, body in (("/internal/plans", {}), ("/internal/undo-usage", {"user_id": "a" * 32, "request_id": "r" * 12}), ("/internal/sign-out", {"token": "x"})):
        assert client.post(path, json=body).status_code == 401, path


def test_sign_out_from_an_app(client, fake):
    _, tok = sign_in(client, fake)
    assert internal(client, "/internal/sign-out", {"token": tok}).json() == {"ok": True}
    assert internal(client, "/internal/session", {"token": tok}).status_code == 401
    assert internal(client, "/internal/sign-out", {"token": "nobody-at-all"}).json() == {"ok": True}


def test_plans_say_what_the_settings_say(make_client):
    with make_client(plan_price="12", plan_currency="USD", plan_price_yearly="120", paddle_price_id_yearly="pri_y") as c:
        p = internal(c, "/internal/plans", {}).json()
        assert [(x["id"], x["price"], x["currency"]) for x in p["plans"]] == [("monthly", "12", "USD"), ("yearly", "120", "USD")]
        assert p["can_subscribe"] and p["links"]["plans"] == ACCOUNT + "/pricing"
        assert SERVICE_KEY not in str(p) and "apikey" not in str(p) and "pri_" not in str(p)
    with make_client(plan_price="12", plan_currency="USD", paddle_api_key=None) as c:
        assert internal(c, "/internal/plans", {}).json()["can_subscribe"] is False


def test_the_pricing_page_lists_the_table(client):
    page = client.get("/pricing").text
    from html import escape
    for _app, _key, credits, en, ar in plans.ACTIONS:
        assert escape(en) in page and re.search(r"[\u0600-\u06ff]", ar) and credits == 1
    assert "compliance analysis" not in page


def test_every_paid_action_of_the_hub_has_its_row():
    api = Path(__file__).resolve().parents[3] / "backend" / "app" / "api"
    used = {a for f in api.glob("*.py") for a in re.findall(r'(?:charged\(|action=)"([a-z ]+)"', f.read_text(encoding="utf-8"))}
    assert used and used <= {k for a, k, *_ in plans.ACTIONS if a == "twin"}, used


# the same list as docs/paid-actions.json of ArchiTwin Concept, whose tests compare it with the buttons
CONCEPT = ["analysis *",
           "analysis compare",
           "generate towers",
           "generate floor plans",
           "generate fixed-size homes",
           "export feasibility_report",
           "export report_link",
           "export client_board_html",
           "export option_board_png",
           "export option_board_pdf",
           "export flythrough",
           "export drawings svg",
           "export drawings dxf",
           "export drawings pdf",
           "export drawings-dxf",
           "export scorecard",
           "export investment_compare",
           "export ifc",
           "export revit",
           "export xlsx",
           "export datasheet",
           "export costplan",
           "export dxf",
           "export 3dm",
           "export obj",
           "export bim",
           "export png",
           "export concept"]


def test_every_paid_action_of_the_concept_app_has_its_row():
    assert sorted(CONCEPT) == sorted(k for a, k, *_ in plans.ACTIONS if a == "spacio")


@pytest.mark.anyio
@pytest.mark.parametrize("amount,cur,words", [("1000", "USD", []), ("1500", "USD", ["PRICE DIFFERS"]), ("1000", "EUR", ["PRICE DIFFERS"])])
async def test_paddle_price_is_compared_at_the_start(amount, cur, words):
    async def answer(req):
        assert req.method == "GET" and req.url.path == "/prices/pri_monthly"
        return httpx.Response(200, json={"data": {"unit_price": {"amount": amount, "currency_code": cur}}})
    s = make_settings(plan_price="10", plan_currency="USD", paddle_price_id_yearly=None)
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        said = await plans.price_warnings(http, s)
    assert len(said) == len(words) and all(w in t for w, t in zip(words, said))


@pytest.mark.anyio
async def test_paddle_not_answering_is_no_reason_not_to_start():
    async def answer(req):
        raise httpx.ConnectError("down")
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        assert "could not be compared" in (await plans.price_warnings(http, make_settings(plan_price="10", plan_currency="USD")))[0]
        assert await plans.price_warnings(http, make_settings(paddle_api_key=None)) == []


@pytest.fixture
def anyio_backend():
    return "asyncio"
