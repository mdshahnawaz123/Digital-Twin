#!/usr/bin/env python3
"""Stops private files, names and keys before they leave this computer.

    python tools/checks/privacy.py                  every file of the version checked out
    python tools/checks/privacy.py A..B             everything that the commits from A to B add (used before a push)

Names of private projects cannot be written in a public repository, so they are read from output/private-words.txt
(one regular expression per line; output/ is never in the repository) or from the PRIVATE_WORDS secret on GitHub.
Made-up keys in tests are allowed one by one in tools/checks/allowed.txt: "file | fingerprint | why" (the fingerprint is
printed with each finding), and files of a kind that is normally refused as "file | file | why".
It prints the file and the line number, never the text it found.
"""
import hashlib
import os
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
FILES = re.compile(r"\.(ifc|ifczip|frag|rvt|rfa|nwd|nwc|dwg|dgn|3dm|skp|sqlite3?|db|pem|key|pfx|p12|age)$|(^|/)\.env(\.(?!example$)[^/]*)?$|(^|/)(data|output)/|\.filled\.", re.I)
KEYS = [("Google key", r"AIza[0-9A-Za-z_-]{30}"), ("AI key", r"\bsk-[A-Za-z0-9_-]{20,}"), ("GitHub token", r"\bgh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"),
        ("Google sign-in secret", r"GOCSPX-[A-Za-z0-9_-]{20,}"), ("Paddle key", r"\bpdl_(live|sdbx)_[A-Za-z0-9_]{20,}"), ("AWS key", r"\bAKIA[0-9A-Z]{16}\b"),
        ("private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----|AGE-SECRET-KEY-1[A-Z0-9]{20,}")]


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True).stdout


def words():
    f = ROOT / "output/private-words.txt"
    text = f.read_text(encoding="utf-8") if f.exists() else os.environ.get("PRIVATE_WORDS", "")
    return [w.strip() for w in text.splitlines() if w.strip() and not w.startswith("#")]


def allowed():
    f = ROOT / "tools/checks/allowed.txt"
    return {tuple(p.strip() for p in s.split("|")[:2]) for s in (f.read_text(encoding="utf-8").splitlines() if f.exists() else []) if s.strip() and not s.startswith("#")}


def main():
    own, fine = words(), allowed()
    look = [(n, re.compile(p)) for n, p in KEYS] + ([("private name", re.compile("|".join(f"(?:{w})" for w in own), re.I))] if own else [])
    found, seen = [], 0

    def check(where, text, file=""):
        for name, p in look:
            for m in p.finditer(text):
                mark = hashlib.sha256(m.group(0).encode()).hexdigest()[:12]
                if (file, mark) not in fine:
                    found.append(f"{where}: {name}" + ("" if name == "private name" else f" (fingerprint {mark})"))
                    break

    def kind(name):
        return FILES.search(name) and (name, "file") not in fine

    span = sys.argv[1] if len(sys.argv) > 1 else None
    if span:        # commit by commit: something added and taken out again would still be sent
        for c in git("rev-list", *span.split()).decode().split():
            check(f"message of {c[:9]}", git("log", "-1", "--format=%an %ae%n%B", c).decode("utf-8", "replace"))
            name, line = "", 0
            for s in git("show", "--format=", "--unified=0", "--no-renames", "-m", c).decode("utf-8", "replace").split("\n"):
                if s.startswith("+++ "):
                    name, seen = s[6:].strip('"\r'), seen + 1
                    if kind(name):
                        found.append(f"{c[:9]} {name}: this kind of file does not belong in the repository")
                    check(f"{c[:9]} file name", name)
                elif s.startswith("@@"):
                    line = int(re.search(r"\+(\d+)", s).group(1)) - 1
                elif s.startswith("+"):
                    line += 1
                    check(f"{c[:9]} {name}:{line}", s, name)
            for name in git("diff-tree", "--no-commit-id", "--name-only", "--diff-filter=AMR", "-r", "-z", "-m", "--root", c).decode("utf-8", "replace").split("\0"):   # binary files have no +++ line
                if name and kind(name) and not any(name in f for f in found):
                    found.append(f"{c[:9]} {name}: this kind of file does not belong in the repository")
    else:
        for name in git("ls-files", "-z").decode("utf-8", "replace").split("\0"):
            path = ROOT / name
            if not name or not path.is_file():
                continue
            seen += 1
            if kind(name):
                found.append(f"{name}: this kind of file does not belong in the repository")
            check("file name", name)
            raw = path.read_bytes()
            if b"\0" not in raw[:4000]:
                for i, s in enumerate(raw.decode("utf-8", "replace").split("\n"), 1):
                    check(f"{name}:{i}", s, name)
    print(f"{seen} files looked at" + ("" if own else "; names of private projects NOT checked: there is no output/private-words.txt and no PRIVATE_WORDS secret"))
    for f in found[:60]:
        print("PRIVATE?", f)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
