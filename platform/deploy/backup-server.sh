#!/bin/bash
# Backups and an uptime check for the small server (account, REA Spacio, Masterplan Twin).
#
#   sudo bash backup-server.sh install   once: nightly backup at 23:17 UTC (03:17 Dubai) + a check every 5 minutes
#   sudo bash backup-server.sh backup    a backup now
#   sudo bash backup-server.sh check     the uptime check now
#   sudo bash backup-server.sh list      the backups on this server
#
# What a backup holds (in /opt/rea/backups/<date>/):
#   - every SQLite database of each service, copied with SQLite's online backup (safe while the apps run): accounts,
#     credits and subscriptions; Masterplan Twin projects, issues and their records;
#   - REA Spacio cloud projects and shared reports (files), without their earlier versions;
#   - on Sundays, also the full data folders (uploaded IFC models, converted models, documents).
# Kept: 14 daily database backups and the last 2 full ones. Backups stay on this server: copy them off it now and then
# (see README.md) so a lost server does not lose them too.
# The uptime check opens each app's health page; after two failures in a row it restarts that service and logs it in
# /var/log/rea-check.log. If HEALTHCHECK_URL is set in .env (e.g. a free healthchecks.io check), it is pinged when all
# is well, so you get an email when the pings stop.
set -euo pipefail
R=/opt/rea/masterplan_twin
D=${REA_DEPLOY_DIR:-$R/platform/deploy}   # override only for testing
B=${REA_BACKUP_DIR:-/opt/rea/backups}
COMPOSE=(docker compose -f "$D/docker-compose.small.yml")
SERVICES=(account spacio twin)

backup_dbs() {  # copy every *.db / *.sqlite under /data with SQLite's backup API into /data/.backup
  local svc="$1"
  "${COMPOSE[@]}" exec -T "$svc" python3 - <<'PY'
import pathlib, sqlite3, shutil
root = pathlib.Path("/data"); out = root / ".backup"
shutil.rmtree(out, ignore_errors=True); out.mkdir()
n = 0
# REA Spacio keeps projects and shared reports as files, not in a database
for name in ("users", "shares"):
    if (root / name).is_dir():
        shutil.copytree(root / name, out / name, ignore=shutil.ignore_patterns("*.tmp", "history"), ignore_dangling_symlinks=True)
        print(f"{name}: {sum(1 for f in (out / name).rglob('*') if f.is_file())} file(s) copied")
for p in list(root.rglob("*.db")) + list(root.rglob("*.sqlite")):
    if out in p.parents:
        continue
    dst = out / str(p.relative_to(root)).replace("/", "__")
    src = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    with sqlite3.connect(dst) as d:
        src.backup(d)
    src.close(); n += 1
print(f"{n} database(s) copied")
PY
}

do_backup() {
  local day; day=$(date -u +%Y-%m-%d)
  local full=0; [ "$(date -u +%u)" = 7 ] && full=1
  [ "${1:-}" = full ] && full=1
  mkdir -p "$B/$day"; chmod 700 "$B"
  for svc in "${SERVICES[@]}"; do
    local vol; vol="$(basename "$D")_${svc}_data"
    docker volume inspect "$vol" >/dev/null 2>&1 || vol="deploy_${svc}_data"
    echo "[$svc] databases"
    backup_dbs "$svc"
    docker run --rm -v "$vol":/v:ro -v "$B/$day":/b alpine sh -c "cd /v && tar czf /b/$svc-databases.tgz .backup"
    if [ "$full" = 1 ]; then
      echo "[$svc] full data folder"
      docker run --rm -v "$vol":/v:ro -v "$B/$day":/b alpine sh -c "cd /v && tar czf /b/$svc-full.tgz --exclude=./.backup ."
    fi
    "${COMPOSE[@]}" exec -T "$svc" python3 -c "import shutil; shutil.rmtree('/data/.backup', ignore_errors=True)"
  done
  cp "$D/.env" "$B/$day/env.backup" 2>/dev/null && chmod 600 "$B/$day/env.backup" || true
  # keep 14 days of database backups and the 2 newest full ones
  ls -1d "$B"/20??-??-?? 2>/dev/null | sort | head -n -14 | while read -r old; do rm -rf "$old"; done
  ls -1 "$B"/20??-??-??/*-full.tgz 2>/dev/null | sort | head -n -6 | while read -r old; do rm -f "$old"; done
  echo "Backup in $B/$day:"; ls -lh "$B/$day"
  df -h / | tail -1 | awk '{print "Disk used: "$5" of "$2}'
}

do_check() {
  local log=/var/log/rea-check.log state=/var/tmp/rea-check; mkdir -p "$state"
  local domain; domain=$(grep -E '^DOMAIN=' "$D/.env" | cut -d= -f2-)
  local ping; ping=$(grep -E '^HEALTHCHECK_URL=' "$D/.env" 2>/dev/null | cut -d= -f2- || true)
  local ok=1
  declare -A url=([account]="https://account.$domain/healthz" [spacio]="https://spacio.$domain/" [twin]="https://twin.$domain/api/health")
  for svc in "${SERVICES[@]}"; do
    if curl -fsS -m 20 -o /dev/null "${url[$svc]}" 2>/dev/null; then
      rm -f "$state/$svc"
    else
      ok=0
      local n; n=$(( $(cat "$state/$svc" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$state/$svc"
      echo "$(date -u '+%F %T') $svc did not answer (${n}x)" >> "$log"
      if [ "$n" -ge 2 ]; then
        "${COMPOSE[@]}" up -d "$svc" >/dev/null 2>&1 && "${COMPOSE[@]}" restart "$svc" >/dev/null 2>&1
        echo "$(date -u '+%F %T') $svc restarted" >> "$log"; echo 0 > "$state/$svc"
      fi
    fi
  done
  if [ "$ok" = 1 ] && [ -n "$ping" ]; then curl -fsS -m 10 -o /dev/null "$ping" || true; fi
}

case "${1:-}" in
  install)
    cat > /etc/cron.d/rea-backup <<EOF
# REA server: nightly backup and uptime check (platform/deploy/backup-server.sh)
17 23 * * * root bash $D/backup-server.sh backup >> /var/log/rea-backup.log 2>&1
*/5 * * * * root bash $D/backup-server.sh check
EOF
    chmod 644 /etc/cron.d/rea-backup
    echo "Installed: nightly backup at 23:17 UTC (03:17 Dubai) and a check every 5 minutes."
    echo "Running a first backup now ..."; do_backup full ;;
  backup) do_backup "${2:-}" ;;
  check) do_check; echo "Check done (log: /var/log/rea-check.log)." ;;
  list) ls -lh "$B"/*/ 2>/dev/null || echo "No backups yet." ;;
  *) echo "Usage: sudo bash backup-server.sh install|backup|check|list"; exit 1 ;;
esac
