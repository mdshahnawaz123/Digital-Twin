#!/bin/bash
# Paste this whole file into Oracle Cloud > Create instance > Advanced options > Management > "Paste cloud-init
# script". The server then installs the REA platform by itself on first boot (about 15-25 minutes), with HTTPS.
#
# Fill in the two lines below before pasting:
#   GITHUB_TOKEN: a fine-grained GitHub token, read-only "Contents" on Digital-Twin and rea-spacio, expiry 7 days.
#                 It is used once to download the code and then removed from the server's git settings.
#                 Revoke it on GitHub after the site is live (cloud-init text stays in the instance metadata).
#   DOMAIN:       your DuckDNS name (the account., spacio. and twin. addresses are under it).
GITHUB_TOKEN="PASTE_TEMP_READONLY_PAT_HERE"
DOMAIN="reaspacio.duckdns.org"
OWNER="mdshahnawaz123"

set -euxo pipefail
exec > /var/log/rea-setup.log 2>&1
U=ubuntu
H=/home/$U
BASE=$H/rea

apt-get update -y
apt-get install -y git curl ca-certificates openssl
curl -fsSL https://get.docker.com | sh
usermod -aG docker $U

# Oracle Ubuntu images block web ports in iptables: open 80 and 443 (the VCN security list must allow them too)
N=$(iptables -L INPUT -n --line-numbers | awk '$2=="REJECT"{print $1; exit}'); N=${N:-1}   # insert before the image's REJECT rule
for p in 443 80; do iptables -C INPUT -m state --state NEW -p tcp --dport $p -j ACCEPT 2>/dev/null || iptables -I INPUT "$N" -m state --state NEW -p tcp --dport $p -j ACCEPT; done
netfilter-persistent save || true

mkdir -p $BASE
cd $BASE
git clone "https://x-access-token:${GITHUB_TOKEN}@github.com/${OWNER}/Digital-Twin.git" masterplan_twin
git clone "https://x-access-token:${GITHUB_TOKEN}@github.com/${OWNER}/rea-spacio.git" rea_spacio
# forget the token: later updates use a fresh token or a deploy key
git -C masterplan_twin remote set-url origin "https://github.com/${OWNER}/Digital-Twin.git"
git -C rea_spacio remote set-url origin "https://github.com/${OWNER}/rea-spacio.git"
chown -R $U:$U $BASE

cd $BASE/masterplan_twin/platform/deploy
cp .env.example .env
sed -i "s/^DOMAIN=.*/DOMAIN=${DOMAIN}/" .env
sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 24)/" .env
sed -i "s/^SERVICE_KEY=.*/SERVICE_KEY=$(openssl rand -base64 48 | tr -d '\n=+\/')/" .env
chmod 600 .env
chown $U:$U .env

docker compose up -d --build
docker compose ps
echo "REA platform started for ${DOMAIN}"
