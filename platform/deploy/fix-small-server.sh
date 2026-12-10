#!/bin/bash
# One-time repair for a small (1 GB) server where the first install stopped:
#  1. the web ports were added after the image's REJECT rule, so they never applied;
#  2. the Masterplan Twin web build ran out of Node memory.
# Run as root: sudo nohup bash fix-small-server.sh >/dev/null 2>&1 &   (log: /var/log/rea-setup.log)
set -uxo pipefail
exec >> /var/log/rea-setup.log 2>&1
echo "=== fix-small-server $(date -u)"

# 1. web ports: remove any misplaced rules, then insert them just before the REJECT rule
for p in 80 443; do
  while iptables -D INPUT -m state --state NEW -p tcp --dport $p -j ACCEPT 2>/dev/null; do :; done
done
N=$(iptables -L INPUT -n --line-numbers | awk '$2=="REJECT"{print $1; exit}')
N=${N:-1}
iptables -I INPUT "$N" -m state --state NEW -p tcp --dport 443 -j ACCEPT
iptables -I INPUT "$N" -m state --state NEW -p tcp --dport 80 -j ACCEPT
netfilter-persistent save || true
iptables -L INPUT -n --line-numbers

# 2. swap must be on (the install creates it); let the Node build use it
swapon --show; free -m
D=/opt/rea/masterplan_twin/platform/deploy
grep -q NODE_OPTIONS $D/twin.Dockerfile || sed -i 's#^RUN npx vite build#ENV NODE_OPTIONS=--max-old-space-size=3072\nRUN npx vite build#' $D/twin.Dockerfile
grep -n "NODE_OPTIONS\|vite build" $D/twin.Dockerfile

# 3. finish the install (clone and .env are already there; builds one image at a time)
set -e
cd $D
for s in account spacio twin; do docker compose -f docker-compose.small.yml build $s; done
docker compose -f docker-compose.small.yml up -d
docker compose -f docker-compose.small.yml ps
touch /opt/rea/.installed
echo "=== REA platform started"
