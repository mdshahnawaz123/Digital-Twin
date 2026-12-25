#!/usr/bin/env python3
"""All automatic tests of Masterplan Twin and the account service with one command, and one report.

    python tools/checks/run.py server      Masterplan Twin's server (about 10 minutes)
    python tools/checks/run.py web         its web app: types and calculations; the IFC converter
    python tools/checks/run.py account     sign-in, credits, subscriptions
    python tools/checks/run.py recovery    backup, restore, update and rollback on a throwaway server (needs Docker, 4 minutes)
    python tools/checks/run.py all

Each group needs its packages installed first (see .github/workflows/tests.yml). The privacy scan always runs.
The report goes to output/checks/report.md (never into the repository). The exit code is 0 only when nothing failed.
"""
import argparse
import datetime
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
PY = sys.executable
NPX = shutil.which("npx") or "npx"
STEPS = {
    "privacy": [("No private files, names or keys", ".", [PY, "tools/checks/privacy.py"])],
    "server": [("Server tests", "backend", [PY, "-m", "pytest", "-q", "-p", "no:cacheprovider"])],
    "web": [("Web app: types", "web", [NPX, "tsc", "--noEmit"]), ("Web app: tests", "web", [NPX, "vitest", "run"]), ("IFC converter", "tools", ["node", "--test", "tests/ifc_space_frag.test.mjs"])],
    "account": [("Account service", "platform/account", [PY, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--ignore", "tests/browser"])],
    "recovery": [("Backup, restore, update, rollback", ".", ["bash", "platform/deploy/tests/recovery_test.sh"])],
}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("groups", nargs="+", choices=["server", "web", "account", "recovery", "all"])
    a = ap.parse_args()
    groups = ["privacy", *(["account", "web", "server", "recovery"] if "all" in a.groups else a.groups)]
    if (ROOT / "output/private-copy.txt").exists():      # the owner's own copy holds private names on purpose; the guard before a push still stops it
        groups.remove("privacy")
        print("-      privacy scan: not done, this is the owner's private copy, which is never pushed as it is")
    results = []
    for g in groups:
        for name, where, cmd in STEPS[g]:
            t = time.time()
            try:
                r = subprocess.run(cmd, cwd=ROOT / where, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3000, env={**os.environ, "PYTHON": PY})
                code, text = r.returncode, r.stdout + r.stderr
            except FileNotFoundError as e:
                code, text = 127, f"{e.filename} is not installed"
            except subprocess.TimeoutExpired:
                code, text = 124, "stopped after 50 minutes"
            text = re.sub(r"\x1b\[[0-9;]*m", "", text).strip()
            count = [s.strip(" =") for s in text.splitlines() if re.search(r"\d+ passed|^\d+ right|^\s*Tests +\d|^# pass|files looked at", s)]
            results.append((name, code, time.time() - t, count[-1] if count else "", text))
            print(f"{'ok    ' if code == 0 else 'FAILED'} {name}  {time.time() - t:.0f} s  {results[-1][3]}", flush=True)
            if code:
                print("\n".join("       " + s for s in text.splitlines()[-40:]), flush=True)
    head = subprocess.run(["git", "log", "-1", "--format=%h %s"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout.strip() or "?"
    bad = [r for r in results if r[1]]
    lines = [f"# Automatic tests, {datetime.datetime.now():%Y-%m-%d %H:%M}", "", f"Version: {head}", "", "| Group | Result | Seconds | Tests |", "|---|---|---|---|"]
    lines += [f"| {n} | {'FAILED' if c else 'passed'} | {s:.0f} | {k} |" for n, c, s, k, _ in results]
    for n, _, _, _, t in bad:
        lines += ["", f"## Failed: {n}", "", "```", *[s[:400] for s in t.splitlines()[-60:]], "```"]
    out = ROOT / "output/checks"
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    print(f"\n{len(results) - len(bad)} groups passed, {len(bad)} failed. Report: output/checks/report.md")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
