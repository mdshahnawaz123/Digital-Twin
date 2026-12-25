#!/bin/bash
# Put sign-in or payment keys into the server's .env without them appearing on screen, in chat or in shell history,
# then restart the account service.  Run on the server:  sudo bash /tmp/set-secret.sh GOOGLE
# Names: GOOGLE, MICROSOFT, FACEBOOK, GITHUB (asks for client id + secret), PADDLE (asks for API key,
# webhook secret, client-side token, monthly and yearly price ids and environment) or BUSINESS (the details shown on the pricing,
# terms, refund, privacy and contact pages: business name, country, support email, prices, currency, refund days)
# or BACKUP (where the encrypted nightly copy goes; see RECOVERY.md)
# or PRICES (only the Pro monthly, Pro yearly and Firm per-user prices shown on the site).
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
ask() {  # prompt until something is entered (3 tries); messages go to the screen, the answer to the caller
  local prompt="$1" hidden="$2" v n
  for n in 1 2 3; do
    if [ "$hidden" = 1 ]; then read -r -s -p "$prompt: " v </dev/tty; echo >&2; else read -r -p "$prompt: " v </dev/tty; fi
    v="$(printf %s "$v" | tr -d '\r' | sed 's/^ *//;s/ *$//')"
    if [ -n "$v" ]; then
      [ "$hidden" = 1 ] && echo "  received ${#v} characters" >&2
      printf %s "$v"; return 0
    fi
    echo "  Nothing was pasted. Copy it again in Paddle, then right-click here to paste and press Enter." >&2
  done
  echo "Nothing changed (no answer after 3 tries)." >&2; exit 1
}
case "${1:-}" in
  GOOGLE|MICROSOFT|FACEBOOK|GITHUB)
    id=$(ask "$1 client ID" 0); sec=$(ask "$1 client secret (hidden, paste ONCE then Enter)" 1)
    echo "Secret received: ${#sec} characters."
    if [ "$1" = GOOGLE ] && { [ "${sec#GOCSPX-}" = "$sec" ] || [ ${#sec} -gt 45 ]; }; then
      echo "A Google client secret starts with GOCSPX- and is about 35 characters. Nothing changed: run again and paste it once."; exit 1; fi
    printf %s "$id" | setv "${1}_CLIENT_ID"; printf %s "$sec" | setv "${1}_CLIENT_SECRET" ;;
  PADDLE)
    envv=$(ask "Paddle environment (sandbox or live)" 0); key=$(ask "Paddle API key (hidden)" 1)
    wh=$(ask "Paddle webhook secret (hidden)" 1); price=$(ask "Paddle MONTHLY price id (pri_...)" 0)
    ctok=$(ask "Paddle client-side token (test_... or live_..., from Developer tools > Authentication)" 0)
    read -r -p "Paddle YEARLY price id (pri_..., or press Enter for none): " yprice; yprice="$(printf %s "$yprice" | tr -d '\r ' )"
    case "$envv" in sandbox|live) ;; *) echo "Environment must be sandbox or live. Nothing changed."; exit 1 ;; esac
    printf %s "$envv" | setv PADDLE_ENV; printf %s "$key" | setv PADDLE_API_KEY
    printf %s "$wh" | setv PADDLE_WEBHOOK_SECRET; printf %s "$price" | setv PADDLE_PRICE_ID
    printf %s "$yprice" | setv PADDLE_PRICE_ID_YEARLY; printf %s "$ctok" | setv PADDLE_CLIENT_TOKEN ;;
  BUSINESS)
    n=$(ask "Business name as it should appear in the Terms" 0); c=$(ask "Country of registration" 0)
    e=$(ask "Support email shown on the site" 0); pm=$(ask "Monthly price (number, e.g. 10)" 0)
    read -r -p "Yearly price (number, e.g. 100, or Enter for none): " py; py="$(printf %s "$py" | tr -d '\r ')"
    cur=$(ask "Currency (e.g. USD)" 0); rd=$(ask "Refund window in days (e.g. 15)" 0)
    printf %s "$n" | setv BUSINESS_NAME; printf %s "$c" | setv BUSINESS_COUNTRY; printf %s "$e" | setv CONTACT_EMAIL
    printf %s "$pm" | setv PLAN_PRICE; printf %s "$py" | setv PLAN_PRICE_YEARLY; printf %s "$cur" | setv PLAN_CURRENCY
    printf %s "$rd" | setv REFUND_DAYS ;;
  PRICES)
    # prices shown on the site; the Paddle prices themselves are changed in the Paddle dashboard
    pm=$(ask "Pro monthly price (number, e.g. 39)" 0)
    read -r -p "Pro yearly price (number, e.g. 390, or Enter for none): " py; py="$(printf %s "$py" | tr -d '\r ')"
    read -r -p "Firm price per user per month (number, e.g. 99, or Enter to hide the Firm plan): " pf; pf="$(printf %s "$pf" | tr -d '\r ')"
    printf %s "$pm" | setv PLAN_PRICE; printf %s "$py" | setv PLAN_PRICE_YEARLY; printf %s "$pf" | setv PLAN_PRICE_FIRM ;;
  BACKUP)
    k=$(ask "Public key for the backups (starts with age1)" 0); u=$(ask "Upload address (hidden, starts with https://)" 1)
    case "$k" in age1*) ;; *) echo "That is not a public key: it starts with age1. Never paste the secret key (AGE-SECRET-KEY-...) here. Nothing changed."; exit 1 ;; esac
    case "$u" in https://*) ;; *) echo "The address must start with https://. Nothing changed."; exit 1 ;; esac
    command -v age >/dev/null || apt-get install -y -qq age >/dev/null || { echo "Could not install the program 'age'. Nothing changed."; exit 1; }
    printf %s "$k" | age -r "$k" -o /dev/null || { echo "The public key is not complete. Nothing changed."; exit 1; }
    printf %s "$k" | setv BACKUP_PUBLIC_KEY; printf %s "${u%/}/" | setv BACKUP_UPLOAD_URL; chmod 600 "$ENVF"
    echo "Saved. Send the first copy now:  sudo bash $(dirname "$ENVF")/backup-server.sh offsite"; exit 0 ;;
  *) echo "Usage: sudo bash set-secret.sh GOOGLE|MICROSOFT|FACEBOOK|GITHUB|PADDLE|BUSINESS|PRICES|BACKUP"; exit 1 ;;
esac
chmod 600 "$ENVF"
cd "$(dirname "$ENVF")" && docker compose -f docker-compose.small.yml up -d --force-recreate account >/dev/null 2>&1
echo "Saved. Account service restarted."
