#!/usr/bin/env bash
# One-time setup of the REA web platform on a free Linux server (Oracle Cloud "Always Free" Ubuntu VM, or any
# Ubuntu 22.04/24.04 machine with 4 GB+ RAM). Run on the server as a normal user with sudo:
#
#   curl -fsSL <raw link to this file> -o setup.sh   (or copy it over)
#   DOMAIN=yourname.duckdns.org MT_REPO=https://github.com/<you>/masterplan_twin.git \
#   SPACIO_REPO=https://github.com/<you>/rea_spacio.git bash setup.sh
#
# Private repos: create a read-only deploy key or a fine-grained token first (GitHub repo -> Settings -> Deploy keys).
# The script never asks for, prints or stores provider or payment keys: you type them into .env afterwards.
set -euo pipefail
: "${DOMAIN:?set DOMAIN, e.g. rea.duckdns.org or example.com}"
: "${MT_REPO:?set MT_REPO (git URL of masterplan_twin)}"
: "${SPACIO_REPO:?set SPACIO_REPO (git URL of rea_spacio)}"
BASE="${BASE:-$HOME/rea}"

echo "== Docker"
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER"
fi

echo "== Firewall: web ports only"
if command -v ufw >/dev/null; then sudo ufw allow 22/tcp; sudo ufw allow 80/tcp; sudo ufw allow 443/tcp; sudo ufw --force enable; fi
# Oracle Ubuntu images also filter with iptables: open 80/443 there too
if sudo iptables -L INPUT -n 2>/dev/null | grep -q "REJECT"; then
  sudo iptables -I INPUT 6 -p tcp --dport 80 -j ACCEPT; sudo iptables -I INPUT 6 -p tcp --dport 443 -j ACCEPT
  sudo sh -c 'command -v netfilter-persistent >/dev/null && netfilter-persistent save || true'
fi

echo "== Code"
mkdir -p "$BASE"
[ -d "$BASE/masterplan_twin/.git" ] || git clone "$MT_REPO" "$BASE/masterplan_twin"
[ -d "$BASE/rea_spacio/.git" ] || git clone "$SPACIO_REPO" "$BASE/rea_spacio"
cd "$BASE/masterplan_twin/platform/deploy"

echo "== Settings"
if [ ! -f .env ]; then
  cp .env.example .env
  sed -i "s/^DOMAIN=.*/DOMAIN=$DOMAIN/" .env
  sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 24)/" .env
  sed -i "s/^SERVICE_KEY=.*/SERVICE_KEY=$(openssl rand -base64 48 | tr -d '\n=+\/')/" .env
  chmod 600 .env
  echo "Created .env with a database password and SERVICE_KEY. Now add ADMIN_EMAILS, the sign-in app keys and Paddle keys:"
  echo "   nano $PWD/.env"
fi

echo "== Start (first build takes 10-20 minutes)"
sudo docker compose up -d --build
sudo docker compose ps
echo
echo "Done. Check https://account.$DOMAIN/healthz, then follow README.md steps 5-7 (provider redirect URLs, Paddle sandbox, tests)."
echo "After editing .env:  cd $PWD && sudo docker compose up -d"
