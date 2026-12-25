#!/bin/bash
# Go back to the version that ran before the last update. It starts the earlier build again, so nothing has to be built.
# Usage (on the server):  sudo bash /opt/rea/masterplan_twin/platform/deploy/rollback-server.sh [account] [spacio] [twin]
# With no names: every service that has an earlier version. Data is not changed. If an update damaged data as well, restore the
# backup made just before it:  backup-server.sh list, then backup-server.sh restore SERVICE <name>-before-update
# Running it a second time goes forward again.
set -euo pipefail
ROOT=${REA_ROOT:-/opt/rea}
R=$ROOT/masterplan_twin
S=$ROOT/rea_spacio
D=$R/platform/deploy
B=${REA_BACKUP_DIR:-/opt/rea/backups}
C=(docker compose -f "$D/docker-compose.small.yml")
SERVICES=()
for a in "$@"; do case "$a" in account|spacio|twin) SERVICES+=("$a") ;; *) echo "Unknown name: $a. Use account, spacio or twin."; exit 1 ;; esac; done
kept() { docker image inspect "rea-previous-$1:latest" >/dev/null 2>&1; }
if [ ${#SERVICES[@]} -eq 0 ]; then for s in account spacio twin; do if kept "$s"; then SERVICES+=("$s"); fi; done; fi
if [ ${#SERVICES[@]} -eq 0 ]; then echo "No earlier version is kept. One is kept from the next successful update on."; exit 1; fi
for s in "${SERVICES[@]}"; do kept "$s" || { echo "There is no earlier version of $s. Nothing was changed."; exit 1; }; done
if [ -z "${REA_LOCKED:-}" ]; then
  mkdir -p "$B"; exec 9>"$B/.lock"; flock -w 60 9 || { echo "A backup, restore or update is still running. Try again later."; exit 1; }
  export REA_LOCKED=1
fi

# the version we go back to may not have the health check yet, so take ours along
TOOLS=$(mktemp -d); trap 'rm -rf "${TOOLS:?}"' EXIT
cp "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/backup-server.sh" "$TOOLS/"

swap_code() {  # HEAD <-> refs/rea/previous
  local g="$1" now; git -C "$g" rev-parse -q --verify refs/rea/previous >/dev/null || return 0
  now=$(git -C "$g" rev-parse HEAD); git -C "$g" reset -q --hard refs/rea/previous; git -C "$g" update-ref refs/rea/previous "$now"
  echo "$(basename "$g") code now at: $(git -C "$g" log --oneline -1)"
}
swap_code "$R"
if [[ " ${SERVICES[*]} " == *" spacio "* ]] && [ -d "$S/.git" ]; then swap_code "$S"; fi

for s in "${SERVICES[@]}"; do
  id=$("${C[@]}" ps -aq "$s" 2>/dev/null | head -1 || true); name="$(basename "$D")-$s"; now=""
  if [ -n "$id" ]; then name=$(docker inspect -f '{{.Config.Image}}' "$id"); now=$(docker inspect -f '{{.Image}}' "$id"); fi
  docker tag "rea-previous-$s:latest" "$name"
  if [ -n "$now" ]; then docker tag "$now" "rea-previous-$s:latest"; fi
done
"${C[@]}" up -d --no-build --no-deps --force-recreate "${SERVICES[@]}"

bad=0
for s in "${SERVICES[@]}"; do
  if bash "$TOOLS/backup-server.sh" healthy "$s" "${REA_WAIT:-120}"; then ok=1; else ok=0; fi
  if [ "$ok" = 1 ]; then echo "$s: the earlier version is running."; else echo "$s DOES NOT ANSWER. See: docker compose -f $D/docker-compose.small.yml logs $s"; bad=1; fi
done
# the web server settings belong to the same version
if "${C[@]}" run --rm --no-deps -T caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1; then "${C[@]}" up -d --no-deps --force-recreate caddy; fi
exit $bad
