"""Run the account service on this computer for the browser walks, with stand-ins for sign-in and Paddle.

Sign-in uses the built-in test account (ACCOUNT_TEST_FAKE_OAUTH, refused on any public or https address).
Paddle is a stand-in inside this process (tests/paddle_stand_in.py): no request ever leaves for Paddle and no card can be entered.
The apps are real: what the service asks them goes through. Started by the walks in this folder; not part of the deployed service.

Only here: /test-checkout is Paddle's payment form; /test-paddle?do=pay|fail|renew|cancel|end|down|up is what happens at Paddle, and its message
arrives signed (tell=0: the message is lost); /test-person?sub=..&name=..&email=.. is the next person who signs in.
"""
import hashlib
import hmac
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
import uvicorn
from fastapi.responses import HTMLResponse

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.config import load_settings  # noqa: E402
from app.main import create_app  # noqa: E402
from tests.paddle_stand_in import HOST, Paddle, iso  # noqa: E402

settings, base = load_settings(), os.environ["BASE_URL"]
paddle = Paddle()


def outside(request: httpx.Request) -> httpx.Response:
    if request.url.host == HOST:
        r = paddle.handler(request)
        if request.method == "POST" and request.url.path == "/transactions":          # the form is a page of this process
            t = list(paddle.txns.values())[-1]
            t["checkout"]["url"] = f"{base}/test-checkout?plan={t['custom_data']['plan']}&_ptxn={t['id']}"
            r = httpx.Response(r.status_code, json={"data": t})
        return r
    if request.url.path.startswith("/internal/"):       # the apps are real: pass it on, Host header included
        with httpx.Client(trust_env=False, timeout=120) as c:
            r = c.post(str(request.url.copy_with(host="127.0.0.1")), content=request.content, headers={k: v for k, v in request.headers.items() if k.lower() in ("x-service-key", "content-type", "host")})
        return httpx.Response(r.status_code, content=r.content)
    return httpx.Response(404, json={"error": "not part of the stand-in"})


app = create_app(settings, http=httpx.AsyncClient(transport=httpx.MockTransport(outside)))


@app.get("/test-checkout", response_class=HTMLResponse)
def test_checkout(plan: str = "", _ptxn: str = ""):
    return f"<h1>Test checkout ({'yearly' if plan == 'yearly' else 'monthly'})</h1><p>This stands in for Paddle's form: no payment.</p><a href='/test-paddle?do=pay&txn={_ptxn}'>Pay (test)</a>"


@app.get("/test-paddle", response_class=HTMLResponse)
async def test_paddle(do: str, txn: str = "", tell: int = 1):
    if do in ("down", "up"):
        paddle.down = do == "down"
        return "ok"
    kind = {"pay": "subscription.created", "fail": "subscription.past_due", "renew": "subscription.updated", "cancel": "subscription.updated", "end": "subscription.canceled"}[do]
    sid = list(paddle.subs)[-1] if paddle.subs else ""
    sub = {"pay": lambda: paddle.pay(txn or None), "fail": lambda: paddle.change(sid, status="past_due"), "renew": lambda: paddle.change(sid, status="active"), "cancel": lambda: paddle.cancel_at_end(sid), "end": lambda: paddle.end(sid)}[do]()
    if tell:
        raw, ts = json.dumps({"event_id": "evt_" + uuid.uuid4().hex, "event_type": kind, "occurred_at": iso(datetime.now(timezone.utc)), "data": sub}).encode(), str(int(time.time()))
        sign = f"ts={ts};h1=" + hmac.new((settings.paddle_webhook_secret or "").encode(), ts.encode() + b":" + raw, hashlib.sha256).hexdigest()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=base) as c:
            r = await c.post("/webhooks/paddle", content=raw, headers={"Paddle-Signature": sign, "Content-Type": "application/json"})
        if r.status_code != 200:
            return HTMLResponse(f"the message was refused: {r.status_code}", 500)
    return f"{do}: {sub['status']} <a href='/billing/done'>Back to ArchiTwin</a>"


@app.get("/test-person", response_class=HTMLResponse)
def test_person(sub: str, name: str, email: str):
    os.environ.update(ACCOUNT_TEST_FAKE_SUB=sub, ACCOUNT_TEST_FAKE_NAME=name, ACCOUNT_TEST_FAKE_EMAIL=email)
    return "ok"


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ["PORT"]), log_level="warning")
