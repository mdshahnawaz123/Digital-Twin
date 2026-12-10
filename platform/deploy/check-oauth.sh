#!/bin/bash
# Check that the server's Google sign-in keys are accepted by Google, without printing them.
# Run on the server: sudo bash /tmp/check-oauth.sh
cd /opt/rea/masterplan_twin/platform/deploy
docker compose -f docker-compose.small.yml exec -T account python - <<'PY'
import os, httpx
cid, sec = os.environ.get("GOOGLE_CLIENT_ID", ""), os.environ.get("GOOGLE_CLIENT_SECRET", "")
print("client id set:", bool(cid), "| ends with googleusercontent.com:", cid.endswith(".apps.googleusercontent.com"))
print("secret set:", bool(sec), "| length:", len(sec), "| starts with GOCSPX-:", sec.startswith("GOCSPX-"), "| spaces:", sec != sec.strip())
try:
    r = httpx.post("https://oauth2.googleapis.com/token", timeout=15, data={
        "client_id": cid, "client_secret": sec, "code": "test-only-invalid-code", "grant_type": "authorization_code",
        "redirect_uri": "https://account.reaspacio.duckdns.org/auth/callback/google"})
    err = r.json().get("error")
    print("Google answered:", r.status_code, err)
    print("=> keys OK (a fake code is expected to fail)" if err == "invalid_grant" else
          "=> Google does not accept this client id/secret yet (wrong secret, or not active yet)" if err in ("invalid_client", "unauthorized_client") else
          "=> unexpected answer")
except Exception as e:
    print("Could not reach Google from the server:", type(e).__name__, e)
PY
