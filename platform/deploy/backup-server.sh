#!/bin/bash
# Backups, restore and an uptime check for the small server (account, REA Spacio, Masterplan Twin).
#
#   sudo bash backup-server.sh install                once: nightly backup at 23:17 UTC (03:17 Dubai) + a check every 5 minutes
#   sudo bash backup-server.sh backup [full]          a backup now
#   sudo bash backup-server.sh list                   the backups on this server, and whether each one was checked
#   sudo bash backup-server.sh verify NAME            open a backup and check every part of it (changes nothing)
#   sudo bash backup-server.sh restore SERVICE NAME [--files] [--yes]
#                                                     put one service back to a backup. SERVICE: account, spacio or twin.
#                                                     --files also brings back uploaded files from the newest full copy
#                                                     (needed on a new, empty server)
#   sudo bash backup-server.sh offsite [NAME]         send an encrypted copy to the second place set in .env
#   sudo bash backup-server.sh check                  the uptime check now
#
# What a backup holds (in /opt/rea/backups/<name>/):
#   - every SQLite database of each service, copied with SQLite's online backup (safe while the apps run): accounts,
#     credits and subscriptions; Masterplan Twin projects, issues and their records;
#   - REA Spacio cloud projects and shared reports (files), without their earlier versions;
#   - on Sundays, also the full data folders (uploaded IFC models, converted models, documents);
#   - manifest.json: a fingerprint of each part, and which version of the code was running.
# Every backup is opened and checked right after it is made. Only a checked backup gets its name; a failed one never
# replaces a good one and never makes older ones disappear.
# Kept: 14 daily backups, the last 2 full copies, and the last 6 made before an update or a restore.
# Second place: with BACKUP_PUBLIC_KEY and BACKUP_UPLOAD_URL in .env each nightly backup is also encrypted and sent there
# (see RECOVERY.md). Without them all backups are on this server only, and a lost server loses them too.
# The uptime check opens each app's health page; after two failures in a row it restarts that service and logs it in
# /var/log/rea-check.log. If HEALTHCHECK_URL is set in .env (e.g. a free healthchecks.io check), it is pinged when all
# is well and the newest backup is less than 26 hours old, so you get an email when the pings stop.
set -euo pipefail
umask 077
R=${REA_ROOT:-/opt/rea}/masterplan_twin
D=${REA_DEPLOY_DIR:-$R/platform/deploy}   # override only for testing
B=${REA_BACKUP_DIR:-/opt/rea/backups}
COMPOSE=(docker compose -f "$D/docker-compose.small.yml")
SERVICES=(account spacio twin)
setting() { grep -E "^$1=" "$D/.env" 2>/dev/null | tail -1 | cut -d= -f2- | sed 's/[[:space:]]#.*$//; s/^[[:space:]]*//; s/[[:space:]]*$//' || true; }
volume() { local v; v="$(basename "$D")_$1_data"; docker volume inspect "$v" >/dev/null 2>&1 || v="deploy_$1_data"; echo "$v"; }
newest() { { ls -1d "$B"/20??-??-??* 2>/dev/null || true; } | sort | tail -1; }
one_at_a_time() {  # a backup, restore or update never runs beside another one
  [ -n "${REA_LOCKED:-}" ] && return 0
  mkdir -p "$B"; exec 9>"$B/.lock"
  flock -w "${1:-1800}" 9 || { echo "Another backup, restore or update is still running. Try again later."; exit 1; }
  export REA_LOCKED=1
}

backup_dbs() {  # copy every *.db / *.sqlite under /data with SQLite's backup API into /data/.backup, and count what is in it
  local svc="$1"
  "${COMPOSE[@]}" exec -T "$svc" python3 - <<'PY'
import json, pathlib, sqlite3, shutil, time
root = pathlib.Path("/data"); out = root / ".backup"
shutil.rmtree(out, ignore_errors=True); out.mkdir()
info = {"databases": {}, "folders": {}, "unreadable": []}
# REA Spacio keeps projects and shared reports as files, not in a database
for name in ("users", "shares"):
    if (root / name).is_dir():
        for attempt in range(5):            # somebody may delete or save a project while it is being copied
            try:
                shutil.rmtree(out / name, ignore_errors=True)
                shutil.copytree(root / name, out / name, ignore=shutil.ignore_patterns("*.tmp", "history"), ignore_dangling_symlinks=True)
                break
            except (shutil.Error, FileNotFoundError):
                if attempt == 4: raise
                time.sleep(1)
        info["folders"][name] = sum(1 for f in (out / name).rglob("*") if f.is_file())
        print(f"{name}: {info['folders'][name]} file(s) copied")
        for f in (out / name).rglob("*.json"):       # damaged on the server already: the backup goes on, and says so
            try: json.loads(f.read_bytes())
            except ValueError: info["unreadable"].append(str(f.relative_to(out)))
for p in sorted(set(root.rglob("*.db")) | set(root.rglob("*.sqlite"))):
    if any(part in (".backup", ".restore") for part in p.relative_to(root).parts):
        continue
    rel = str(p.relative_to(root)); dst = out / rel.replace("/", "__")
    src = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    d = sqlite3.connect(dst)
    with d:
        src.backup(d)
    src.close()
    d.execute("PRAGMA journal_mode=DELETE")          # one file that needs no -wal file beside it
    tables = [r[0] for r in d.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    rows = {}
    for t in tables:
        try: rows[t] = d.execute('SELECT count(*) FROM "%s"' % t.replace('"', '""')).fetchone()[0]
        except sqlite3.Error: pass                   # a search index of a kind this SQLite does not know
    d.close(); info["databases"][dst.name] = {"path": rel, "rows": rows}
print(f"{len(info['databases'])} database(s) copied")
(out / "contents.json").write_text(json.dumps(info))
PY
}

manifest() {  # write manifest.json for the folder $1 with the name $2
  local twin spacio
  twin=$(git -C "$R" rev-parse HEAD 2>/dev/null || echo unknown); spacio=$(git -C "$R/../rea_spacio" rev-parse HEAD 2>/dev/null || echo unknown)
  python3 - "$1" "$2" "$twin" "$spacio" <<'PY'
import hashlib, json, pathlib, sys, time
d, name, twin, spacio = pathlib.Path(sys.argv[1]), *sys.argv[2:]
def fp(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()
files = {p.name: {"sha256": fp(p), "size": p.stat().st_size} for p in sorted(d.iterdir()) if p.name != "manifest.json"}
(d / "manifest.json").write_text(json.dumps({"name": name, "made": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "code": {"masterplan_twin": twin, "rea_spacio": spacio}, "files": files}, indent=1))
PY
}

verify_dir() {  # open every part of the backup in $1; prints what is in it; fails if anything is damaged or missing
  python3 - "$1" <<'PY'
import hashlib, json, pathlib, shutil, sqlite3, sys, tarfile, tempfile
d = pathlib.Path(sys.argv[1]); bad = []
if not d.is_dir(): sys.exit(f"No backup at {d}")
man = json.loads((d / "manifest.json").read_text()) if (d / "manifest.json").exists() else None
if man is None: print("  Note: made before checks existed, so there are no fingerprints to compare with.")
else:
    for name, want in man["files"].items():
        p = d / name
        if not p.exists(): bad.append(f"{name} is missing"); continue
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
        if h.hexdigest() != want["sha256"]: bad.append(f"{name} is not the file that was written")
def unpack(tar, to): tar.extractall(to, filter="data") if hasattr(tarfile, "data_filter") else tar.extractall(to)
sets = sorted(d.glob("*-databases.tgz"))
if not sets: bad.append("it holds no databases")
for t in sets:
    svc = t.name[:-len("-databases.tgz")]; tmp = pathlib.Path(tempfile.mkdtemp(prefix=".verify-", dir=d.parent))
    try:
        with tarfile.open(t) as tar: unpack(tar, tmp)
        root = tmp / ".backup"; info = json.loads((root / "contents.json").read_text()) if (root / "contents.json").exists() else {"databases": {}, "folders": {}}
        dbs = [p for p in root.iterdir() if p.is_file() and p.suffix in (".db", ".sqlite")]
        for name in info["databases"]:
            if not (root / name).exists(): bad.append(f"{svc}: database {name} is missing")
        for p in dbs:
            c = sqlite3.connect(p)
            try:
                res = c.execute("PRAGMA integrity_check").fetchone()[0]
                if res != "ok": bad.append(f"{svc}: {p.name}: {res}")
                for table, n in info["databases"].get(p.name, {}).get("rows", {}).items():
                    have = c.execute('SELECT count(*) FROM "%s"' % table.replace('"', '""')).fetchone()[0]
                    if have != n: bad.append(f"{svc}: {p.name}: {table} has {have} rows, expected {n}")
            except sqlite3.DatabaseError as e: bad.append(f"{svc}: {p.name}: {e}")
            finally: c.close()
        count = 0
        for name, n in info["folders"].items():
            have = [f for f in (root / name).rglob("*") if f.is_file()]; count += len(have)
            if len(have) != n: bad.append(f"{svc}: {name} has {len(have)} files, expected {n}")
            for f in have:
                if f.suffix == ".json":
                    try: json.loads(f.read_bytes())
                    except ValueError:
                        if str(f.relative_to(root)) not in info.get("unreadable", []): bad.append(f"{svc}: {f.relative_to(root)} cannot be read")
                        else: print(f"  WARNING {svc}: {f.relative_to(root)} was already damaged on the server when this backup was made. An earlier backup may hold a good one.")
        rows = sum(sum(v["rows"].values()) for v in info["databases"].values())
        print(f"  {svc}: {len(dbs)} database(s), {rows} records, {count} project and report files")
        if not dbs and not count and svc != "spacio": bad.append(f"{svc}: nothing in it")
    except (tarfile.TarError, OSError, EOFError, ValueError) as e: bad.append(f"{t.name}: {e}")
    finally: shutil.rmtree(tmp, ignore_errors=True)
for t in sorted(d.glob("*-full.tgz")):
    try:
        n = 0
        with tarfile.open(t) as tar:
            for m in tar: n += m.isfile()
        print(f"  {t.name}: {n} files")
    except (tarfile.TarError, OSError, EOFError) as e: bad.append(f"{t.name}: {e}")
if bad: print("DAMAGED:"); [print("  -", b) for b in bad]; sys.exit(1)
print("  Checked: everything can be opened.")
PY
}

tidy() {  # only called after a good backup
  local old day
  { ls -1d "$B"/20??-??-?? 2>/dev/null || true; } | sort | head -n -14 | while read -r old; do rm -rf "${old:?}"; done
  { ls -1d "$B"/20??-??-??_* 2>/dev/null || true; } | sort | head -n -6 | while read -r old; do rm -rf "${old:?}"; done
  { ls -1 "$B"/20??-??-??/*-full.tgz 2>/dev/null || true; } | sort | head -n -6 | while read -r old; do
    rm -f "${old:?}"; day="$(dirname "$old")"
    python3 -c "import json,sys; p=sys.argv[1]+'/manifest.json'; m=json.load(open(p)); m['files'].pop(sys.argv[2],None); json.dump(m,open(p,'w'),indent=1)" "$day" "$(basename "$old")" 2>/dev/null || true
  done
}

make_backup() {  # make_backup NAME FULL(0/1): made in a hidden folder, checked, and only then given its name
  local name="${1:?}" full="$2" svc vol f
  local new="${B:?}/.new-$name"
  mkdir -p "$B"; chmod 700 "$B"; rm -rf "${new:?}"; mkdir "$new" || return 1
  for svc in "${SERVICES[@]}"; do
    vol=$(volume "$svc")
    echo "[$svc] databases"
    backup_dbs "$svc" || { echo "Could not copy the data of $svc."; return 1; }
    docker run --rm -v "$vol":/v:ro -v "$new":/b alpine sh -c "cd /v && tar czf /b/$svc-databases.tgz .backup" || return 1
    if [ "$full" = 1 ]; then
      echo "[$svc] full data folder"
      docker run --rm -v "$vol":/v:ro -v "$new":/b alpine sh -c "cd /v && tar czf /b/$svc-full.tgz --exclude=./.backup --exclude=./.restore ." || return 1
    fi
    "${COMPOSE[@]}" exec -T "$svc" python3 -c "import shutil; shutil.rmtree('/data/.backup', ignore_errors=True)" || return 1
  done
  if [ -f "$D/.env" ]; then cp "$D/.env" "$new/env.backup" && chmod 600 "$new/env.backup" || return 1; fi
  if [ "$full" = 0 ]; then   # a second backup of the same day keeps that day's full copy
    for f in "$B/$name"/*-full.tgz; do if [ -f "$f" ]; then cp -l "$f" "$new/" || return 1; fi; done
  fi
  manifest "$new" "$name" || return 1
  echo "Checking the new backup"
  if ! verify_dir "$new"; then
    rm -rf "${B:?}/.failed"; mv "$new" "$B/.failed"
    echo "BACKUP FAILED the check. It is in $B/.failed; the earlier backups are untouched."; return 1
  fi
  rm -rf "${B:?}/.old"; if [ -d "$B/$name" ]; then mv "$B/$name" "$B/.old" || return 1; fi
  mv "$new" "$B/$name" || return 1
  rm -rf "${B:?}/.old"
  tidy
}

do_backup() {
  local day full=0; day=$(date -u +%Y-%m-%d)
  if [ "$(date -u +%u)" = 7 ] || [ "${1:-}" = full ]; then full=1; fi
  make_backup "$day" "$full" || { echo "NO NEW BACKUP WAS MADE."; exit 1; }
  echo "Backup in $B/$day:"; ls -lh "$B/$day"
  df -h "$B" | tail -1 | awk '{print "Disk used: "$5" of "$2}'
}

do_offsite() {  # do_offsite NAME: one encrypted file, readable only with the private key that is NOT on this server
  local name="${1:?}" key url file
  key=$(setting BACKUP_PUBLIC_KEY); url=$(setting BACKUP_UPLOAD_URL)
  if [ -z "$key" ] || [ -z "$url" ]; then echo "No second place set: this backup is only on this server (see RECOVERY.md)."; return 0; fi
  command -v age >/dev/null || { echo "The program 'age' is missing. Run: sudo apt-get install -y age"; return 1; }
  file="${B:?}/.send-$name.tar.age"
  tar -C "$B" -cf - "$name" | age -r "$key" -o "$file" || { rm -f "${file:?}"; echo "Could not encrypt the backup. Check BACKUP_PUBLIC_KEY in .env."; return 1; }
  # the address may contain a secret, so it is given to curl on its standard input and never printed
  if printf 'url = "%srea-%s.tar.age"\n' "$url" "$name" | curl -fsS --retry 3 -m 7200 -o /dev/null -T "$file" -K - 2>/dev/null; then
    echo "Encrypted copy sent to the second place: rea-$name.tar.age ($(du -h "$file" | cut -f1))"; rm -f "${file:?}"
  else rm -f "${file:?}"; echo "THE ENCRYPTED COPY WAS NOT SENT. Check BACKUP_UPLOAD_URL in .env (it may have expired)."; return 1; fi
}

healthy() {  # healthy SERVICE [SECONDS]: does the app itself answer, inside its container
  local url; case "$1" in account) url=http://127.0.0.1:8080/healthz ;; spacio) url=http://127.0.0.1:8080/ ;; twin) url=http://127.0.0.1:8000/api/health ;; esac
  local host; host="$1.$(setting DOMAIN)"            # REA Spacio answers only to its own address
  for _ in $(seq 1 $(( ${2:-90} / 3 ))); do
    "${COMPOSE[@]}" exec -T "$1" python3 -c "
import sys, urllib.request, urllib.error
class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
try: code = urllib.request.build_opener(urllib.request.ProxyHandler({}), Stay).open(urllib.request.Request('$url', headers={'Host': '$host'}), timeout=10).status
except urllib.error.HTTPError as e: code = e.code
sys.exit(0 if code < 400 else 1)" >/dev/null 2>&1 && return 0
    sleep 3
  done
  return 1
}

do_restore() {
  local svc="" name="" files=0 yes=0 a
  for a in "$@"; do case "$a" in --files) files=1 ;; --yes) yes=1 ;; -*) echo "Unknown option $a"; exit 1 ;; *) if [ -z "$svc" ]; then svc="$a"; else name="$a"; fi ;; esac; done
  if [ -z "$svc" ] || [ -z "$name" ] || [[ " ${SERVICES[*]} " != *" $svc "* ]]; then echo "Usage: sudo bash backup-server.sh restore account|spacio|twin NAME [--files] [--yes]   (names: backup-server.sh list)"; exit 1; fi
  local dir="$B/$name" fulldir="" d
  if [[ "$name" == */* ]] || [ ! -f "$dir/$svc-databases.tgz" ]; then echo "No backup of $svc with the name $name."; exit 1; fi
  echo "Checking backup $name"; verify_dir "$dir" || { echo "Nothing was changed."; exit 1; }
  if [ "$files" = 1 ]; then
    for d in "$B"/20??-??-??*; do if [ -f "$d/$svc-full.tgz" ] && [[ ! "$(basename "$d")" > "$name" ]]; then fulldir="$d"; fi; done
    [ -n "$fulldir" ] || { echo "There is no full copy of $svc from $name or earlier. Try without --files."; exit 1; }
    echo "Uploaded files come from the full copy of $(basename "$fulldir")."
  fi
  echo; echo "This puts $svc back to $name. Everything saved in $svc after that is replaced. $svc is off for a short time."
  echo "The present state is backed up first, so this can be undone."
  if [ "$yes" = 0 ]; then read -r -p "Type the name of the service to go on: " a </dev/tty; [ "$a" = "$svc" ] || { echo "Nothing changed."; exit 1; }; fi

  local safe undo; safe="$(date -u +%Y-%m-%d_%H%M%S)-before-restore"; undo="sudo bash backup-server.sh restore $svc $safe"
  echo "Backing up the present state as $safe"
  if ! make_backup "$safe" 0; then      # a damaged database cannot be copied the normal way: keep its files as they are
    echo "The normal backup did not work. Keeping the raw data folder of $svc instead."
    safe="$safe-raw"; undo="by hand, from the raw copy in $B/$safe"; mkdir -p "$B/$safe"
    "${COMPOSE[@]}" stop "$svc"
    docker run --rm -v "$(volume "$svc")":/v:ro -v "$B/$safe":/b alpine sh -c "cd /v && tar czf /b/$svc-raw.tgz --exclude=./.backup ." || { "${COMPOSE[@]}" start "$svc"; echo "Could not keep a copy of the present state. Nothing was changed."; exit 1; }
  fi
  "${COMPOSE[@]}" stop "$svc"
  "${COMPOSE[@]}" run --rm --no-deps -T -u 0 --entrypoint python3 -v "$dir":/b:ro ${fulldir:+-v "$fulldir":/f:ro} "$svc" - "$svc" <<'PY' || { echo; echo "THE RESTORE STOPPED HALFWAY and $svc is off. Run the same restore again. To return to the state before it: $undo"; exit 1; }
import json, os, pathlib, shutil, sqlite3, sys, tarfile
svc = sys.argv[1]; root = pathlib.Path("/data"); tmp = root / ".restore"
own = root.stat(); shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir()
def unpack(p, to):
    with tarfile.open(p) as t: t.extractall(to, filter="data") if hasattr(tarfile, "data_filter") else t.extractall(to)
full = pathlib.Path(f"/f/{svc}-full.tgz")
if full.exists(): unpack(full, root); print("uploaded files are back")
unpack(f"/b/{svc}-databases.tgz", tmp); src = tmp / ".backup"
info = json.loads((src / "contents.json").read_text()) if (src / "contents.json").exists() else None
dbs = [(src / n, v["path"]) for n, v in info["databases"].items()] if info else [(p, p.name.replace("__", "/")) for p in src.iterdir() if p.suffix in (".db", ".sqlite")]
for p, rel in dbs:
    dst = (root / rel).resolve()
    if root.resolve() not in dst.parents: sys.exit(f"unexpected path {rel}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    for end in ("-wal", "-shm", "-journal"): pathlib.Path(str(dst) + end).unlink(missing_ok=True)   # they belong to the replaced file
    os.replace(p, dst); c = sqlite3.connect(dst); res = c.execute("PRAGMA integrity_check").fetchone()[0]; c.close()
    if res != "ok": sys.exit(f"{rel}: {res}")
    print("database is back:", rel)
for name in ("users", "shares"):
    have, new = root / name, src / name
    if not new.is_dir(): continue
    keep = {f.relative_to(new) for f in new.rglob("*") if f.is_file()}
    for f in list(have.rglob("*")) if have.is_dir() else []:       # files made after the backup go; earlier versions of projects stay
        r = f.relative_to(have)
        if f.is_file() and r not in keep and "history" not in r.parts: f.unlink()
    for r in keep:
        (have / r).parent.mkdir(parents=True, exist_ok=True); shutil.copy2(new / r, have / r)
    print(f"{name}: {len(keep)} file(s) are back")
shutil.rmtree(tmp)
for base, _, files in os.walk(root):
    for n in [base] + [os.path.join(base, f) for f in files]:
        if os.lstat(n).st_uid != own.st_uid: os.chown(n, own.st_uid, own.st_gid, follow_symlinks=False)
PY
  "${COMPOSE[@]}" up -d --no-deps "$svc"
  if healthy "$svc"; then echo "$svc answers again, with the data of $name."; else echo "$svc does not answer yet. See: docker compose -f $D/docker-compose.small.yml logs $svc"; exit 1; fi
  echo "To undo this restore: $undo"
}

do_list() {
  local d ok=0
  for d in "$B"/20??-??-??*; do
    [ -d "$d" ] || continue; ok=1
    printf '%-38s %6s  %s%s\n' "$(basename "$d")" "$(du -sh "$d" | cut -f1)" "$([ -f "$d/manifest.json" ] && echo "checked" || echo "not checked")" "$(ls "$d"/*-full.tgz >/dev/null 2>&1 && echo ", with uploaded files" || true)"
  done
  [ "$ok" = 1 ] || echo "No backups yet."
}

do_check() {
  local log=${REA_CHECK_LOG:-/var/log/rea-check.log} state=/var/tmp/rea-check; mkdir -p "$state"
  local domain ping last n svc ok=1; domain=$(setting DOMAIN); ping=$(setting HEALTHCHECK_URL)
  declare -A url=([account]="https://account.$domain/healthz" [spacio]="https://spacio.$domain/" [twin]="https://twin.$domain/api/health")
  for svc in "${SERVICES[@]}"; do
    if curl -fsS -m 20 -o /dev/null "${url[$svc]}" 2>/dev/null; then
      rm -f "${state:?}/${svc:?}"
    else
      ok=0
      n=$(( $(cat "$state/$svc" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$state/$svc"
      echo "$(date -u '+%F %T') $svc did not answer (${n}x)" >> "$log"
      if [ "$n" -ge 2 ]; then
        # not while a restore or an update has the service off on purpose
        if [ -e "$B/.lock" ] && ! flock -n "$B/.lock" true; then echo "$(date -u '+%F %T') $svc is being worked on, left alone" >> "$log"; continue; fi
        "${COMPOSE[@]}" up -d "$svc" >/dev/null 2>&1 && "${COMPOSE[@]}" restart "$svc" >/dev/null 2>&1
        echo "$(date -u '+%F %T') $svc restarted" >> "$log"; echo 0 > "$state/$svc"
      fi
    fi
  done
  last=$(newest || true)
  if [ -n "$last" ] && [ $(( $(date +%s) - $(stat -c %Y "$last") )) -gt 93600 ]; then
    ok=0; echo "$(date -u '+%F %T') the newest backup is older than 26 hours" >> "$log"
  fi
  if [ "$ok" = 1 ] && [ -n "$ping" ]; then curl -fsS -m 10 -o /dev/null "$ping" || true; fi
}

case "${1:-}" in
  install)
    cat > /etc/cron.d/rea-backup <<EOF
# REA server: nightly backup and uptime check (platform/deploy/backup-server.sh)
17 23 * * * root bash $D/backup-server.sh nightly >> /var/log/rea-backup.log 2>&1
*/5 * * * * root bash $D/backup-server.sh check
EOF
    chmod 644 /etc/cron.d/rea-backup
    echo "Installed: nightly backup at 23:17 UTC (03:17 Dubai) and a check every 5 minutes."
    echo "Running a first backup now ..."; one_at_a_time; do_backup full; do_offsite "$(date -u +%Y-%m-%d)" ;;
  backup) one_at_a_time; do_backup "${2:-}" ;;
  nightly) one_at_a_time; do_backup; do_offsite "$(date -u +%Y-%m-%d)" ;;
  before-update) one_at_a_time; make_backup "$(date -u +%Y-%m-%d_%H%M%S)-before-update" 0 ;;
  verify) [ -n "${2:-}" ] || { echo "Which backup? See: backup-server.sh list"; exit 1; }; verify_dir "$B/$2" ;;
  restore) shift; one_at_a_time 60; do_restore "$@" ;;
  offsite) one_at_a_time; n="${2:-$(basename "$(newest)")}"; [ -d "$B/$n" ] || { echo "No backup $n"; exit 1; }; do_offsite "$n" ;;
  healthy) healthy "$2" "${3:-90}" ;;
  check) do_check; echo "Check done (log: /var/log/rea-check.log)." ;;
  list) do_list ;;
  *) echo "Usage: sudo bash backup-server.sh install|backup [full]|list|verify NAME|restore SERVICE NAME [--files]|offsite [NAME]|check"; exit 1 ;;
esac
