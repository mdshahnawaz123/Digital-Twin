#!/bin/bash
# Google Cloud: paste this whole file into Compute Engine > Create instance > Advanced > Automation > "Startup script".
# On first boot the server installs the platform by itself (about 25-40 minutes on the free e2-micro), with HTTPS.
# Google runs the startup script on every boot; after the first install it only makes sure the apps are running.
#
# Fill in the line below before pasting:
#   GITHUB_TOKEN: a fine-grained GitHub token, read-only "Contents" on Digital-Twin and rea-spacio, expiry 7 days.
#                 It is used once to download the code and then removed from the server's git settings.
#                 Revoke it on GitHub after the site is live (the startup script stays in the instance metadata).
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
