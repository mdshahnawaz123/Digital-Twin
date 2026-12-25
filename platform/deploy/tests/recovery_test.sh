#!/bin/bash
# Backup, restore, update and rollback, tried for real on a throwaway server in Docker. Needs Docker, git, python3 and (for the
# second place) age. It never touches /opt/rea: everything is in a temporary folder and in a Docker project of its own.
#   bash platform/deploy/tests/recovery_test.sh
# Three small stand-in apps keep their data the way the real ones do (SQLite, project files, uploaded models).
set -uo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
W=$(mktemp -d /tmp/rea-recovery-XXXXXX); export REA_ROOT=$W/server REA_BACKUP_DIR=$W/backups REA_WAIT=12
PASS=0; FAIL=0
ok() { PASS=$((PASS+1)); echo "  ok    $1"; }
no() { FAIL=$((FAIL+1)); echo "  WRONG $1"; [ -f "$W/log" ] && tail -15 "$W/log" | sed 's/^/        | /'; }
is() { if [ "$2" = "$3" ]; then ok "$1"; else no "$1 (got '$2', expected '$3')"; fi; }
run() { "$@" >"$W/log" 2>&1; }
D=$REA_ROOT/masterplan_twin/platform/reatest$$
finish() {
  docker compose -f "$D/docker-compose.small.yml" down -v --remove-orphans >/dev/null 2>&1
  docker images --format '{{.Repository}}:{{.Tag}}' | grep -E "^(reatest$$-|rea-previous-(account|spacio|twin):)" | xargs -r docker rmi -f >/dev/null 2>&1
  [ -n "${WEB:-}" ] && kill "$WEB" 2>/dev/null
  docker run --rm -v "$W":/w alpine sh -c 'rm -rf /w/backups /w/server' >/dev/null 2>&1; rm -rf "${W:?}"
}
trap finish EXIT
if [ -n "$(docker images --format '{{.Repository}}' | grep '^rea-previous-')" ]; then echo "This machine keeps versions of a real server (rea-previous-*). The test is not run here."; trap - EXIT; exit 2; fi

# --- a small "GitHub" with the two repositories; the deploy folder gets a name of its own so that Docker keeps it apart
mkdir -p "$W/src/masterplan_twin/platform/reatest$$/app" "$W/src/rea_spacio"
P=$W/src/masterplan_twin/platform/reatest$$
for f in backup-server update-server rollback-server; do sed "s#platform/deploy#platform/reatest$$#g" "$HERE/$f.sh" > "$P/$f.sh"; done
cat > "$P/app/app.py" <<'PY'
import http.server, os, pathlib, sqlite3
V = "1"; svc = os.environ["SVC"]; data = pathlib.Path("/data"); port = 8000 if svc == "twin" else 8080
db = data / {"account": "account.db", "twin": "db/masterplan.sqlite"}.get(svc, "none")
if svc != "spacio": db.parent.mkdir(exist_ok=True); c = sqlite3.connect(db); c.execute("PRAGMA journal_mode=WAL"); c.execute("CREATE TABLE IF NOT EXISTS t(id INTEGER PRIMARY KEY, name TEXT)"); c.commit(); c.close()
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if svc == "spacio" and self.headers["Host"] != "spacio.example.test" and self.path == "/": self.send_error(403); return     # as REA Spacio does
        self.send_response(303 if self.path == "/" else 200); self.send_header("Location", "/nowhere"); self.end_headers(); self.wfile.write(V.encode())
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
PY
cat > "$P/app/Dockerfile" <<'DF'
FROM python:3.12-slim
COPY app.py /app.py
RUN useradd --system --uid 10001 rea && mkdir -p /data && chown rea /data
USER rea
CMD ["python3", "/app.py"]
DF
{ echo "services:"; echo "  caddy: { image: alpine, command: [sleep, infinity] }"
  for s in account spacio twin; do echo "  $s: { build: ./app, environment: { SVC: $s }, volumes: ['${s}_data:/data'], init: true, stop_grace_period: 1s }"; done
  echo "volumes: { account_data: {}, spacio_data: {}, twin_data: {} }"; } > "$P/docker-compose.small.yml"
echo 1 > "$W/src/rea_spacio/VERSION"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
publish() { local r; for r in masterplan_twin rea_spacio; do git -C "$W/src/$r" add -A; git -C "$W/src/$r" commit -qm "$1" --allow-empty; git -C "$W/src/$r" -c push.negotiate=false push -q origin HEAD:main; done; }
for r in masterplan_twin rea_spacio; do git init -q --bare -b main "$W/github-$r"; git -C "$W/src/$r" init -q -b main; git -C "$W/src/$r" remote add origin "file://$W/github-$r"; done
publish "version 1"
mkdir -p "$REA_ROOT"; for r in masterplan_twin rea_spacio; do git clone -q --depth 1 "file://$W/github-$r" "$REA_ROOT/$r"; done
printf 'DOMAIN=example.test\nSERVICE_KEY=not-a-real-key\n' > "$D/.env"
C=(docker compose -f "$D/docker-compose.small.yml"); BK="$D/backup-server.sh"
in_app() { "${C[@]}" exec -T "$1" python3 -c "$2"; }
sql() { in_app "$1" "import sqlite3; c=sqlite3.connect('/data/$2'); r=c.execute('''$3''').fetchall(); c.commit(); print(r[0][0] if r else '')"; }
version() { in_app "$1" "import urllib.request as u; print(u.urlopen('http://127.0.0.1:$([ "$1" = twin ] && echo 8000 || echo 8080)/healthz').read().decode())" 2>/dev/null; }
up() { run "${C[@]}" up -d --build && for s in account spacio twin; do bash "$BK" healthy $s 30 || no "$s starts"; done; }
seed() {
  sql account account.db "INSERT INTO t(name) VALUES ('ann'),('bob'),('cem')" >/dev/null; sql twin db/masterplan.sqlite "INSERT INTO t(name) VALUES ('project one'),('project two')" >/dev/null
  in_app twin "import pathlib; p=pathlib.Path('/data/incoming'); p.mkdir(exist_ok=True); (p/'model.ifc').write_bytes(b'IFC'*1000)"
  in_app spacio "
import json, pathlib
d=pathlib.Path('/data/users/u1/projects/p1'); (d/'history').mkdir(parents=True); (d/'project.json').write_text(json.dumps({'gfa': 7200})); (d/'history'/'1.json').write_text('{}')"
}
gfa() { in_app spacio "import json; print(json.load(open('/data/users/u1/projects/p1/project.json'))['gfa'])"; }

echo "1. Backup"
up; seed
run bash "$BK" list && ok "with no backup at all, the list still works" || no "with no backup at all, the list still works"
run bash "$BK" before-update && ok "an update can make the very first backup" || no "an update can make the very first backup"
run bash "$BK" backup full && ok "a full backup is made" || no "a full backup is made"
DAY=$(basename "$(ls -1d "$REA_BACKUP_DIR"/20??-??-?? | tail -1)")
run bash "$BK" verify "$DAY" && ok "it opens and passes the check" || no "it opens and passes the check"
grep -q 'account: 1 database(s), 3 records' "$W/log" && ok "the check counts the accounts" || no "the check counts the accounts"
run bash "$BK" list; grep -q "$DAY .*checked, with uploaded files" "$W/log" && ok "the list shows it as checked" || no "the list shows it as checked"
is "only the owner can read it" "$(stat -c %a "$REA_BACKUP_DIR")" 700

echo "2. Restore after a mistake"
sql account account.db "DELETE FROM t WHERE id > 1" >/dev/null; sql account account.db "INSERT INTO t(name) VALUES ('new after backup')" >/dev/null
in_app spacio "
import json, pathlib
pathlib.Path('/data/users/u1/projects/p1/project.json').write_text(json.dumps({'gfa': 1})); d=pathlib.Path('/data/users/u1/projects/later'); d.mkdir(); (d/'project.json').write_text('{}')"
run bash "$BK" restore account "$DAY" --yes && ok "account is restored" || no "account is restored"
is "the three accounts are back, nothing else" "$(sql account account.db "SELECT group_concat(name) FROM t")" "ann,bob,cem"
is "REA Spacio was not touched by that" "$(gfa)" 1
run bash "$BK" restore spacio "$DAY" --yes && ok "REA Spacio is restored" || no "REA Spacio is restored"
is "the project has its old area again" "$(gfa)" 7200
is "a project made later is gone, earlier versions stay" "$(in_app spacio "import os; b='/data/users/u1/projects/'; print(os.path.exists(b+'later/project.json'), os.path.exists(b+'p1/history/1.json'))")" "False True"
is "the app can write its files" "$(in_app spacio "import os; print(os.access('/data/users/u1/projects/p1/project.json', os.W_OK))")" True
UNDO=$(grep -o '20[0-9_-]*-before-restore' "$W/log" | tail -1)
run bash "$BK" restore spacio "$UNDO" --yes; is "and the restore itself can be undone" "$(gfa)" 1
run bash "$BK" restore spacio "$DAY" --yes

echo "3. Damaged backups"
cp -R "$REA_BACKUP_DIR/$DAY" "$REA_BACKUP_DIR/2020-01-01"; printf 'XXXX' | dd of="$REA_BACKUP_DIR/2020-01-01/account-databases.tgz" bs=1 seek=60 conv=notrunc 2>/dev/null
run bash "$BK" verify 2020-01-01 && no "a damaged backup is found" || ok "a damaged backup is found"
run bash "$BK" restore account 2020-01-01 --yes && no "and is refused" || ok "and is refused"
is "nothing was changed" "$(sql account account.db "SELECT count(*) FROM t")" 3
rm -rf "${REA_BACKUP_DIR:?}/2020-01-01"
in_app spacio "open('/data/users/u1/projects/p1/project.json','w').write('{\"gfa\": 72')"
mv "$REA_BACKUP_DIR/$DAY" "$REA_BACKUP_DIR/2020-01-02"      # as if it was made on an earlier day
run bash "$BK" backup && grep -q 'WARNING spacio: users/u1/projects/p1/project.json' "$W/log" && ok "one damaged project does not stop the backup of everybody, and is named" || no "one damaged project does not stop the backup of everybody, and is named"
DAY=2020-01-02; run bash "$BK" restore spacio "$DAY" --yes; is "an earlier backup repairs it" "$(gfa)" 7200
in_app account "
f=open('/data/account.db','r+b'); f.seek(0); f.write(b'broken'*200); f.close()
import os; [os.path.exists('/data/account.db'+e) and os.remove('/data/account.db'+e) for e in ('-wal','-shm')]"
run bash "$BK" backup && no "a destroyed database stops the backup, loudly" || ok "a destroyed database stops the backup, loudly"
[ -d "$REA_BACKUP_DIR/$DAY" ] && ok "and the good backups stay" || no "and the good backups stay"
run bash "$BK" restore account "$DAY" --yes; is "a destroyed database is repaired" "$(sql account account.db "SELECT count(*) FROM t")" 3
ls "$REA_BACKUP_DIR"/*-before-restore-raw/account-raw.tgz >/dev/null 2>&1 && ok "its broken files were kept, for study" || no "its broken files were kept, for study"

echo "4. A lost server"
run "${C[@]}" down -v; up
is "the new server is empty" "$(sql account account.db "SELECT count(*) FROM t")" 0
for s in account spacio twin; do run bash "$BK" restore $s "$DAY" --files --yes || no "$s comes back"; done
is "accounts, projects, designs and models are back" "$(sql account account.db "SELECT count(*) FROM t") $(sql twin db/masterplan.sqlite "SELECT count(*) FROM t") $(gfa) $(in_app twin "import os; print(os.path.getsize('/data/incoming/model.ifc'))")" "3 2 7200 3000"

echo "5. Second place, encrypted"
if command -v age >/dev/null; then
  age-keygen -o "$W/key" 2>/dev/null; mkdir "$W/away"
  python3 - "$W/away" <<'PY' &
import http.server, pathlib, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_PUT(self): pathlib.Path(sys.argv[1], self.path.split("/")[-1]).write_bytes(self.rfile.read(int(self.headers["Content-Length"]))); self.send_response(200); self.end_headers()
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", 18099), H).serve_forever()
PY
  WEB=$!; sleep 1
  printf 'BACKUP_PUBLIC_KEY=%s\nBACKUP_UPLOAD_URL=http://127.0.0.1:18099/secret-part/\n' "$(age-keygen -y "$W/key")" >> "$D/.env"
  NO_PROXY=127.0.0.1 no_proxy=127.0.0.1 run bash "$BK" offsite "$DAY" && ok "the copy is sent" || no "the copy is sent"
  grep -q secret-part "$W/log" && no "the secret address is not shown" || ok "the secret address is not shown"
  grep -aq 'not-a-real-key' "$W/away/rea-$DAY.tar.age" && no "it cannot be read without the key" || ok "it cannot be read without the key"
  mkdir "$W/back"; age -d -i "$W/key" "$W/away/rea-$DAY.tar.age" | tar -C "$W/back" -xf - && diff -r "$W/back/$DAY" "$REA_BACKUP_DIR/$DAY" && ok "with the key it is the same backup" || no "with the key it is the same backup"
  kill "$WEB"; WEB=""; NO_PROXY=127.0.0.1 no_proxy=127.0.0.1 run bash "$BK" offsite "$DAY" && no "a failed sending is reported" || ok "a failed sending is reported"
else echo "  (age is not installed: not tried)"; fi

echo "6. Update and rollback"
UPD="$D/update-server.sh"; RB="$D/rollback-server.sh"
run bash "$RB"; grep -q 'No earlier version is kept' "$W/log" && ok "no earlier version yet: it says so" || no "no earlier version yet: it says so"
sed -i 's/^V = "1"/V = "2"/' "$P/app/app.py"; echo 2 > "$W/src/rea_spacio/VERSION"; publish "version 2"
run bash "$UPD" account spacio && ok "the update works" || no "the update works"
is "the new version runs" "$(version account)$(version spacio)" 22; is "a service that was not named stays" "$(version twin)" 1
ls -d "$REA_BACKUP_DIR"/*-before-update >/dev/null 2>&1 && ok "data was backed up before it" || no "data was backed up before it"
run bash "$RB" && ok "rollback reports success" || no "rollback reports success"
is "rollback: the old version runs again" "$(version account)$(version spacio)" 11
is "with the old code" "$(cat "$REA_ROOT/rea_spacio/VERSION")" 1; is "and all data" "$(sql account account.db "SELECT count(*) FROM t") $(gfa)" "3 7200"
run bash "$RB" && ok "and so does going forward" || no "and so does going forward"
is "a second time goes forward again" "$(version account)$(version spacio)" 22
cp "$P/app/app.py" "$W/good.py"; sed -i '1i raise SystemExit("broken on purpose")' "$P/app/app.py"; publish "version 3, does not start"
run bash "$UPD" account spacio && no "an update that does not start is reported" || ok "an update that does not start is reported"
grep -q 'The version before is running again. No data' "$W/log" && ok "it says that the version before is back" || no "it says that the version before is back"
is "and the version before runs again by itself" "$(version account)$(version spacio)" 22
run bash "$RB"; grep -q 'No earlier version is kept' "$W/log" && ok "the broken version is not offered later" || no "the broken version is not offered later"
cp "$W/good.py" "$P/app/app.py"; echo 'RUN false' >> "$P/app/Dockerfile"; publish "version 4, does not build"
run bash "$UPD" account spacio; grep -q 'Building account did not work. The site runs as before' "$W/log" && ok "an update that does not build is reported" || no "an update that does not build is reported"
is "the site was not touched" "$(version account)$(version spacio)$(cat "$REA_ROOT/rea_spacio/VERSION")" 222
mv "$W/github-rea_spacio" "$W/away-from-github"
run bash "$UPD" spacio && no "GitHub not reachable: reported" || ok "GitHub not reachable: reported"
grep -q 'Nothing was changed' "$W/log" && ok "before anything was changed" || no "before anything was changed"
( exec 9>"$REA_BACKUP_DIR/.lock"; flock 9; run timeout 70 bash "$BK" restore account "$DAY" --yes ) && no "two at the same time are not possible" || ok "two at the same time are not possible"

echo; echo "$PASS right, $FAIL wrong"; [ "$FAIL" = 0 ]
