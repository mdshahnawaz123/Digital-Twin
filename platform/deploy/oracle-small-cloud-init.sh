#!/bin/bash
# Oracle Cloud, small free server (VM.Standard.E2.1.Micro: 1 core, 1 GB, x86) with Ubuntu 24.04:
# Create instance > Advanced options > Management > "Choose cloud-init script file" (this file) or paste it.
# On first boot the server installs the platform by itself (about 30-45 minutes on 1 GB), with HTTPS.
# Safe to run again: after the first install it only makes sure the apps are running.
#
# Fill in the line below before pasting:
#   GITHUB_TOKEN: a fine-grained GitHub token, read-only "Contents" on Digital-Twin and rea-spacio, expiry 7 days.
#                 It is used once to download the code and then removed from the server's git settings.
#                 Revoke it on GitHub after the site is live (cloud-init text stays in the instance metadata).
GITHUB_TOKEN="PASTE_TOKEN_HERE"
DOMAIN="reaspacio.duckdns.org"
OWNER="mdshahnawaz123"

set -euxo pipefail
exec >> /var/log/rea-setup.log 2>&1
BASE=/opt/rea
DEPLOY=$BASE/masterplan_twin/platform/deploy

if [ -f $BASE/.installed ]; then          # later boots: just start the apps
  cd $DEPLOY && docker compose -f docker-compose.small.yml up -d
  exit 0
fi

# 1 GB of memory is tight for building and running three apps: add 4 GB of swap first
if [ ! -f /swapfile ]; then
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
  sysctl -w vm.swappiness=60
fi

apt-get update -y
apt-get install -y git curl ca-certificates openssl

# Oracle Ubuntu images block web ports in iptables: open 80 and 443 (the VCN security list allows them too)
N=$(iptables -L INPUT -n --line-numbers | awk '$2=="REJECT"{print $1; exit}'); N=${N:-1}   # insert before the image's REJECT rule
for p in 443 80; do iptables -C INPUT -m state --state NEW -p tcp --dport $p -j ACCEPT 2>/dev/null || iptables -I INPUT "$N" -m state --state NEW -p tcp --dport $p -j ACCEPT; done
netfilter-persistent save || true
command -v docker || (curl -fsSL https://get.docker.com | sh)

mkdir -p $BASE && cd $BASE
[ -d masterplan_twin ] || git clone --depth 1 "https://x-access-token:${GITHUB_TOKEN}@github.com/${OWNER}/Digital-Twin.git" masterplan_twin
[ -d rea_spacio ] || git clone --depth 1 "https://x-access-token:${GITHUB_TOKEN}@github.com/${OWNER}/rea-spacio.git" rea_spacio
# forget the token: later updates use a fresh token or a deploy key
git -C masterplan_twin remote set-url origin "https://github.com/${OWNER}/Digital-Twin.git"
git -C rea_spacio remote set-url origin "https://github.com/${OWNER}/rea-spacio.git"

cd $DEPLOY
if [ ! -f .env ]; then
  cp .env.example .env
  sed -i "s/^DOMAIN=.*/DOMAIN=${DOMAIN}/" .env
  sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=unused-on-small-server/" .env
  sed -i "s/^SERVICE_KEY=.*/SERVICE_KEY=$(openssl rand -base64 48 | tr -d '\n=+\/')/" .env
  chmod 600 .env
fi

# build one image at a time so the builds do not compete for memory
for s in account spacio twin; do docker compose -f docker-compose.small.yml build $s; done
docker compose -f docker-compose.small.yml up -d
docker compose -f docker-compose.small.yml ps
touch $BASE/.installed
echo "REA platform started for ${DOMAIN}"
