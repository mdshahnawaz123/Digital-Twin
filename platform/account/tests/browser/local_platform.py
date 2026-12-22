"""Run the account service on this computer for the browser walk, with stand-ins for sign-in and Paddle.

Sign-in uses the built-in test account (ACCOUNT_TEST_FAKE_OAUTH, refused on any public or https address).
Paddle is a stand-in inside this process: no request ever leaves for Paddle and no card can be entered.
Started by funnel_playwright.js; not part of the deployed service.
"""
import json
import os
import sys
from pathlib import Path

import httpx
import uvicorn
from fastapi.responses import HTMLResponse

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.config import load_settings  # noqa: E402
from app.main import create_app  # noqa: E402


def paddle(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    base = os.environ["BASE_URL"]
    if url.endswith("/customers"):
        return httpx.Response(201, json={"data": {"id": "ctm_test1"}})
    if url.endswith("/transactions"):
        plan = json.loads(request.content)["custom_data"]["plan"]
        return httpx.Response(201, json={"data": {"id": "txn_test1", "checkout": {"url": f"{base}/test-checkout?plan={plan}"}}})
    if url.endswith("/internal/delete-user"):       # the app is real: pass it on, Host header included
        with httpx.Client(trust_env=False) as c:
            r = c.post(str(request.url.copy_with(host="127.0.0.1")), content=request.content, headers={k: v for k, v in request.headers.items() if k.lower() in ("x-service-key", "content-type", "host")})
        return httpx.Response(r.status_code, content=r.content)
    return httpx.Response(404, json={"error": "not part of the stand-in"})


app = create_app(load_settings(), http=httpx.AsyncClient(transport=httpx.MockTransport(paddle)))


@app.get("/test-checkout", response_class=HTMLResponse)
def test_checkout(plan: str = ""):
    return f"<h1>Test checkout ({'yearly' if plan == 'yearly' else 'monthly'})</h1><p>The walk stops here: no payment.</p>"


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ["PORT"]), log_level="warning")
