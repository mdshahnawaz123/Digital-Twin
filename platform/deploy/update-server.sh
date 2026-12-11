#!/bin/bash
# Bring the server up to the latest code on GitHub and rebuild the named services.
# Usage (on the server):  sudo bash /opt/rea/masterplan_twin/platform/deploy/update-server.sh [account] [spacio] [twin]
# With no names it rebuilds only the account service. The server .env is untracked, so it is kept.
set -euo pipefail
R=/opt/rea/masterplan_twin
D=$R/platform/deploy
SERVICES=("$@"); [ ${#SERVICES[@]} -eq 0 ] && SERVICES=(account)

cd "$R"
git fetch -q --depth 1 origin main
git reset -q --hard FETCH_HEAD
echo "Code now at: $(git log --oneline -1)"
if [[ " ${SERVICES[*]} " == *" spacio "* ]] && [ -d /opt/rea/rea_spacio/.git ]; then
  git -C /opt/rea/rea_spacio fetch -q --depth 1 origin main && git -C /opt/rea/rea_spacio reset -q --hard FETCH_HEAD \
    && echo "REA Spacio now at: $(git -C /opt/rea/rea_spacio log --oneline -1)" \
    || echo "Could not update /opt/rea/rea_spacio from GitHub; building the copy already on the server."
fi

cd "$D"
for s in "${SERVICES[@]}"; do
  echo "Building $s ..."
  docker compose -f docker-compose.small.yml build "$s"
done
docker compose -f docker-compose.small.yml up -d "${SERVICES[@]}"
sleep 8
docker compose -f docker-compose.small.yml ps
if [[ " ${SERVICES[*]} " == *" account "* ]]; then
  docker compose -f docker-compose.small.yml exec -T account python3 -c "import urllib.request;print('account health:', urllib.request.urlopen('http://127.0.0.1:8080/healthz').read().decode())" || echo "account health check failed: see docker compose logs account"
fi
echo "Update finished."
