#!/bin/bash
# Put sign-in or payment keys into the server's .env without them appearing on screen, in chat or in shell history,
# then restart the account service.  Run on the server:  sudo bash /tmp/set-secret.sh GOOGLE
# Names: GOOGLE, MICROSOFT, FACEBOOK, GITHUB (asks for client id + secret) or PADDLE (asks for API key,
# webhook secret, price id and environment).
set -euo pipefail
ENVF=/opt/rea/masterplan_twin/platform/deploy/.env
[ -f "$ENVF" ] || { echo "No .env at $ENVF"; exit 1; }
setv() {  # printf %s VALUE | setv KEY   (replace or append; the value is passed via stdin/env, not arguments)
  local k="$1"
  REA_V="$(cat)" python3 -c '
import os,re,sys
p,k,v=sys.argv[1],sys.argv[2],os.environ["REA_V"]
s=open(p).read(); line=k+"="+v
pat=re.compile(r"^"+re.escape(k)+r"=.*$", re.M)
s=pat.sub(lambda m: line, s) if pat.search(s) else s.rstrip("\n")+"\n"+line+"\n"
open(p,"w").write(s)' "$ENVF" "$k"
}
ask() { local prompt="$1" hidden="$2" v; if [ "$hidden" = 1 ]; then read -r -s -p "$prompt: " v; echo >&2; else read -r -p "$prompt: " v; fi; v="$(printf %s "$v" | tr -d '\r' | sed 's/^ *//;s/ *$//')"; [ -n "$v" ] || { echo "Empty, nothing changed."; exit 1; }; printf %s "$v"; }
case "${1:-}" in
  GOOGLE|MICROSOFT|FACEBOOK|GITHUB)
    id=$(ask "$1 client ID" 0); sec=$(ask "$1 client secret (hidden, paste ONCE then Enter)" 1)
    echo "Secret received: ${#sec} characters."
    if [ "$1" = GOOGLE ] && { [ "${sec#GOCSPX-}" = "$sec" ] || [ ${#sec} -gt 45 ]; }; then
      echo "A Google client secret starts with GOCSPX- and is about 35 characters. Nothing changed: run again and paste it once."; exit 1; fi
    printf %s "$id" | setv "${1}_CLIENT_ID"; printf %s "$sec" | setv "${1}_CLIENT_SECRET" ;;
  PADDLE)
    envv=$(ask "Paddle environment (sandbox or live)" 0); key=$(ask "Paddle API key (hidden)" 1)
    wh=$(ask "Paddle webhook secret (hidden)" 1); price=$(ask "Paddle price id (pri_...)" 0)
    printf %s "$envv" | setv PADDLE_ENV; printf %s "$key" | setv PADDLE_API_KEY
    printf %s "$wh" | setv PADDLE_WEBHOOK_SECRET; printf %s "$price" | setv PADDLE_PRICE_ID ;;
  *) echo "Usage: sudo bash set-secret.sh GOOGLE|MICROSOFT|FACEBOOK|GITHUB|PADDLE"; exit 1 ;;
esac
chmod 600 "$ENVF"
cd "$(dirname "$ENVF")" && docker compose -f docker-compose.small.yml up -d --force-recreate account >/dev/null 2>&1
echo "Saved. Account service restarted."
