"""T-037: apps settle deferred or retried charges by account id with the service key, never with a stored session."""
import re
import uuid

from tests.conftest import ACCOUNT, internal, sign_in


def _uid(client, tok):
    return internal(client, "/internal/session", {"token": tok}).json()["user"]["id"]


def body(uid, rid=None, **kw):
    return {"user_id": uid, "app": kw.get("app", "twin"), "action": kw.get("action", "ifc upload"), "request_id": rid or uuid.uuid4().hex}


def test_service_key_required(client, fake):
    _, tok = sign_in(client, fake)
    uid = _uid(client, tok)
    assert internal(client, "/internal/usage-by-user", body(uid), key="").status_code == 401
    assert internal(client, "/internal/usage-by-user", body(uid), key="w" * 40).status_code == 401
    # a browser session alone cannot use it either
    assert client.post("/internal/usage-by-user", json=body(uid)).status_code == 401


def test_charges_once_per_request_id(client, fake):
    _, tok = sign_in(client, fake)
    uid = _uid(client, tok)
    rid = uuid.uuid4().hex
    r = internal(client, "/internal/usage-by-user", body(uid, rid))
    assert r.status_code == 200 and r.json()["charged"] is True and r.json()["credits"] == 499
    r = internal(client, "/internal/usage-by-user", body(uid, rid))
    assert r.status_code == 200 and r.json()["repeat"] is True and r.json()["credits"] == 499


def test_still_charges_after_sign_out(client, fake):
    """Work that finished after the user signed out is still charged once (the session is not needed)."""
    _, tok = sign_in(client, fake)
    uid = _uid(client, tok)
    csrf = re.search(r'name="csrf" value="([0-9a-f]+)"', client.get("/").text).group(1)
    client.post("/logout", data={"csrf": csrf}, headers={"Origin": ACCOUNT})
    assert internal(client, "/internal/session", {"token": tok}).status_code == 401
    r = internal(client, "/internal/usage-by-user", body(uid))
    assert r.status_code == 200 and r.json()["charged"] is True


def test_input_checked_and_unknown_account(client, fake):
    _, tok = sign_in(client, fake)
    uid = _uid(client, tok)
    assert internal(client, "/internal/usage-by-user", body("Z" * 32)).status_code in (400, 422)
    assert internal(client, "/internal/usage-by-user", body(uid, app="Twin!")).status_code == 400
    assert internal(client, "/internal/usage-by-user", body(uid, action="x;rm")).status_code == 400
    assert internal(client, "/internal/usage-by-user", body(uid, rid="short")).status_code == 400
    assert internal(client, "/internal/usage-by-user", body("0" * 32)).status_code == 404


def test_out_of_credits_is_402(make_client, fake):
    with make_client(free_credits=1) as c:
        _, tok = sign_in(c, fake)
        uid = _uid(c, tok)
        assert internal(c, "/internal/usage-by-user", body(uid)).status_code == 200
        assert internal(c, "/internal/usage-by-user", body(uid)).status_code == 402
