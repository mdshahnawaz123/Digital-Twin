#!/bin/bash
# Builds REA for Revit and its installer, and writes the files the account site serves:
#   platform/account/app/static/downloads/rea-revit/
#     REA-for-Revit-Setup-<version>.exe   (used by automatic updates; checked by SHA-256)
#     REA-for-Revit-Setup.exe             (the download button)
#     latest.json                         (version, url, sha256, notes)
# Release a new version: raise <Version> in REA.Revit/REA.Revit.csproj and REA.Revit.Setup/REA.Revit.Setup.csproj
# (keep them equal), run this script, commit, then update the server. Installed add-ins pick it up within 12 hours.
# Needs the .NET 10 SDK (builds the Windows targets with EnableWindowsTargeting on any OS).
set -euo pipefail
cd "$(dirname "$0")/.."
NOTES="${1:-}"
V=$(sed -n 's:.*<Version>\(.*\)</Version>.*:\1:p' REA.Revit/REA.Revit.csproj | head -1)
VS=$(sed -n 's:.*<Version>\(.*\)</Version>.*:\1:p' REA.Revit.Setup/REA.Revit.Setup.csproj | head -1)
[ "$V" = "$VS" ] || { echo "Version mismatch: add-in $V, setup $VS"; exit 1; }
OUT=../account/app/static/downloads/rea-revit
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

dotnet build REA.Revit/REA.Revit.csproj -c Release -nologo -v q
for t in net48 net8.0-windows net10.0-windows; do
  mkdir -p "$WORK/payload/$t"
  cp REA.Revit/bin/Release/$t/REA.Revit.dll REA.Revit/bin/Release/$t/Newtonsoft.Json.dll "$WORK/payload/$t/"
done
rm -f REA.Revit.Setup/payload.zip
(cd "$WORK/payload" && python3 -c "
import zipfile, os
with zipfile.ZipFile('../payload.zip', 'w', zipfile.ZIP_DEFLATED) as z:
    for root, _, files in os.walk('.'):
        for f in sorted(files):
            p = os.path.join(root, f); z.write(p, os.path.relpath(p, '.'))
")
cp "$WORK/payload.zip" REA.Revit.Setup/payload.zip
dotnet build REA.Revit.Setup/REA.Revit.Setup.csproj -c Release -nologo -v q
rm -f REA.Revit.Setup/payload.zip

mkdir -p "$OUT"
EXE="REA-for-Revit-Setup-$V.exe"
cp REA.Revit.Setup/bin/Release/net48/REA-for-Revit-Setup.exe "$OUT/$EXE"
cp "$OUT/$EXE" "$OUT/REA-for-Revit-Setup.exe"
SHA=$(sha256sum "$OUT/$EXE" | cut -d' ' -f1)
python3 - "$OUT/latest.json" "$V" "$SHA" "$NOTES" <<'PY'
import json, sys
out, v, sha, notes = sys.argv[1:]
json.dump({"version": v, "url": f"https://account.reaspacio.duckdns.org/downloads/rea-revit/REA-for-Revit-Setup-{v}.exe",
           "sha256": sha, "notes": notes}, open(out, "w"), indent=2)
PY
# keep only the current versioned installer (older ones are not needed: updates always go to the newest)
find "$OUT" -name 'REA-for-Revit-Setup-*.exe' ! -name "$EXE" -delete
ls -l "$OUT"; cat "$OUT/latest.json"
