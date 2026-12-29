#!/bin/bash
# Bring the server up to the latest code on GitHub and rebuild (or fast-pull from GHCR) the named services.
# Usage (on the server):  sudo bash /opt/rea/masterplan_twin/platform/deploy/update-server.sh [--pull] [account] [spacio] [twin] [--no-backup]
# With --pull, pulls pre-built linux/amd64 images from GHCR (~20s) instead of building on the 1 GB server.
# With no names it updates only the account service. The server .env is untracked, so it is kept.
#
# Safe order: get the new code (if that fails, nothing changed) -> back up all data -> remember the running version ->
# build/pull -> start -> ask each app for an answer. If one does not answer, the version before is started again by itself.
# To go back later, by hand:  sudo bash .../rollback-server.sh [account] [spacio] [twin]
set -euo pipefail
ROOT=${REA_ROOT:-/opt/rea}
R=$ROOT/masterplan_twin
S=$ROOT/rea_spacio
D=$R/platform/deploy
B=${REA_BACKUP_DIR:-/opt/rea/backups}
SERVICES=(); BACKUP=1; PULL_MODE=0
for a in "$@"; do case "$a" in
  --no-backup) BACKUP=0 ;;
  --pull) PULL_MODE=1 ;;
  account|spacio|twin) SERVICES+=("$a") ;;
  *) echo "Unknown name: $a. Use account, spacio, twin, --pull or --no-backup."; exit 1 ;;
esac; done
if [ ${#SERVICES[@]} -eq 0 ]; then SERVICES=(account); fi
C=(docker compose -f "$D/docker-compose.small.yml")
if [ "$PULL_MODE" = 1 ]; then
  C+=(-f "$D/docker-compose.ghcr.yml")
fi

mkdir -p "$B"; chmod 700 "$B"; exec 9>"$B/.lock"
flock -w 1800 9 || { echo "A backup, restore or other update is still running. Try again later."; exit 1; }
export REA_LOCKED=1

# 1. the new code, before anything is touched
has_spacio=0; if [[ " ${SERVICES[*]} " == *" spacio "* ]] && [ -d "$S/.git" ]; then has_spacio=1; fi
git -C "$R" fetch -q --depth 1 origin main || { echo "Could not get Masterplan Twin from GitHub. Nothing was changed; the site runs as before."; exit 1; }
if [ "$has_spacio" = 1 ]; then
  git -C "$S" fetch -q --depth 1 origin main || { echo "Could not get REA Spacio from GitHub. Nothing was changed; the site runs as before."; exit 1; }
fi

# 2. a backup of all data, with the new backup script (the one on the server may be older)
TOOLS=$(mktemp -d); trap 'rm -rf "${TOOLS:?}"' EXIT
git -C "$R" show FETCH_HEAD:platform/deploy/backup-server.sh > "$TOOLS/backup-server.sh"
git -C "$R" show FETCH_HEAD:platform/deploy/rollback-server.sh > "$TOOLS/rollback-server.sh"
if [ "$BACKUP" = 1 ]; then
  echo "Backing up all data first ..."
  bash "$TOOLS/backup-server.sh" before-update || { echo "The backup did not work, so the update was not started. The site runs as before. (Only if you accept the risk: --no-backup)"; exit 1; }
fi

# 3. remember what runs now
declare -A NAME
for s in "${SERVICES[@]}"; do
  id=$("${C[@]}" ps -aq "$s" 2>/dev/null | head -1 || true); NAME[$s]="$(basename "$D")-$s"
  if [ -n "$id" ]; then
    NAME[$s]=$(docker inspect -f '{{.Config.Image}}' "$id")
    img_id=$(docker inspect -f '{{.Image}}' "$id")
    if docker image inspect "$img_id" >/dev/null 2>&1; then
      docker tag "$img_id" "rea-previous-$s:latest"; echo "Kept the running version of $s."
    else
      echo "Note: running image of $s is no longer in local cache; skipping previous-tag snapshot."
    fi
  fi
done
git -C "$R" update-ref refs/rea/previous HEAD
git -C "$R" reset -q --hard FETCH_HEAD
echo "Code now at: $(git -C "$R" log --oneline -1)"
if [ "$has_spacio" = 1 ]; then
  git -C "$S" update-ref refs/rea/previous HEAD
  git -C "$S" reset -q --hard FETCH_HEAD
  echo "REA Spacio now at: $(git -C "$S" log --oneline -1)"
fi

# 4. build or fast-pull from GHCR; the running site is not touched until all images are ready
cd "$D"
if [ "$PULL_MODE" = 1 ]; then
  echo "Pulling pre-built GHCR images for: ${SERVICES[*]} ..."
  if ! "${C[@]}" pull "${SERVICES[@]}"; then
    git -C "$R" reset -q --hard refs/rea/previous
    if [ "$has_spacio" = 1 ]; then git -C "$S" reset -q --hard refs/rea/previous; fi
    echo "Pulling GHCR images did not work. The site runs as before, and the code on the server is back at the version before."; exit 1
  fi
else
  for s in "${SERVICES[@]}"; do
    echo "Building $s ..."
    if ! "${C[@]}" build "$s"; then
      git -C "$R" reset -q --hard refs/rea/previous
      if [ "$has_spacio" = 1 ]; then git -C "$S" reset -q --hard refs/rea/previous; fi
      for p in "${SERVICES[@]}"; do if docker image inspect "rea-previous-$p:latest" >/dev/null 2>&1; then docker tag "rea-previous-$p:latest" "${NAME[$p]}"; fi; done
      echo "Building $s did not work. The site runs as before, and the code on the server is back at the version before."; exit 1
    fi
  done
fi
# An update that was interrupted while recreating a container leaves the old one renamed
# "<id>_deploy-<service>-1", and the next "up" then fails with "container name already in use".
# Those leftovers hold no data (the data is in the named volumes), so remove them first.
clear_leftovers() {
  docker ps -a --format '{{.ID}} {{.Names}}' | awk '$2 ~ /^[0-9a-f]{12}_deploy-/ {print $1, $2}' | while read -r id name; do
    echo "Removing leftover container $name from an interrupted update"
    docker rm -f "$id" >/dev/null || true
  done
}
clear_leftovers
if ! "${C[@]}" up -d "${SERVICES[@]}"; then
  echo "Starting the services failed once; clearing leftovers and trying again ..."
  clear_leftovers
  "${C[@]}" up -d --force-recreate "${SERVICES[@]}" || true      # an app that does not start is caught by the check below
fi

# 5. does each app answer? if not, put the version before back
failed=()
for s in "${SERVICES[@]}"; do
  if bash "$TOOLS/backup-server.sh" healthy "$s" "${REA_WAIT:-120}"; then echo "$s answers."; else failed+=("$s"); fi
done
if [ ${#failed[@]} -gt 0 ]; then
  echo "NOT ANSWERING after the update: ${failed[*]}"; "${C[@]}" logs --tail 15 "${failed[@]}" || true
  # all updated services go back together, so that they keep fitting each other
  if bash "$TOOLS/rollback-server.sh" "${SERVICES[@]}"; then
    # the version that did not work must not be offered as "the version before"
    for s in "${SERVICES[@]}"; do docker rmi "rea-previous-$s:latest" >/dev/null 2>&1 || true; done
    git -C "$R" update-ref -d refs/rea/previous; if [ "$has_spacio" = 1 ]; then git -C "$S" update-ref -d refs/rea/previous; fi
    echo "THE UPDATE DID NOT WORK. The version before is running again. No data was changed by going back."
  else echo "THE UPDATE DID NOT WORK, and going back needs your attention: see the lines above."; fi
  exit 1
fi

# The web server reads its settings only when it starts. Check the new ones first: with a mistake in them the old ones keep running.
if "${C[@]}" run --rm --no-deps -T caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >"$TOOLS/caddy-check.log" 2>&1; then
  "${C[@]}" up -d --no-deps --force-recreate caddy
else
  echo "The new Caddyfile has a mistake, so the running web server was left as it is:"; tail -5 "$TOOLS/caddy-check.log"
fi
"${C[@]}" ps
echo "Update finished. To go back: sudo bash $D/rollback-server.sh ${SERVICES[*]}"
