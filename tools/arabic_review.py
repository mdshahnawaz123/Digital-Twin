"""One list of all Arabic for a native reviewer: the Hub, and the account website with its privacy page.

    python tools/arabic_review.py hub arabic-hub.csv              (UTF-8, opens in Excel)
    python tools/arabic_review.py account arabic-account.csv

Hub: web/src/locales/ar.review.json. Account website: arabic.py, arabic_account.py and privacy.py in platform/account/app.
Newest first; the last two columns are for the reviewer. Nothing is changed in the apps. Needs only Python itself."""
import csv, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEAD = ["No.", "New in", "Where (key)", "English", "Arabic", "OK? (yes / no)", "Better Arabic"]


def hub():
    s = json.loads((ROOT / "web/src/locales/ar.review.json").read_text(encoding="utf-8"))["strings"]
    order = sorted(s, key=lambda k: s[k].get("new", ""), reverse=True)
    return [[s[k].get("new", "before phase 2"), k, s[k]["en"], s[k]["ar"], "yes" if s[k].get("reviewed") else ""] for k in order]


def account():
    sys.path.insert(0, str(ROOT / "platform/account"))
    from app import arabic, arabic_account, privacy

    def plain(pattern):         # a pattern as a sentence: each open place as {0}, {1}
        n = iter(range(9))
        p = re.sub(r"\((?!\?)[^()]*\)", lambda m: "{%d}" % next(n) if re.search(r"[.\\]", m[0]) else m[0], pattern.replace(r"\(", "‹").replace(r"\)", "›"))
        p = p.replace("(?:person|people)", "people").replace(".+", "...").replace("[Ss]", "S").replace("[Pp]", "P")
        return re.sub(r"(\w)\?(?=[ ,.]|$)", r"\1", p).replace("‹", "(").replace("›", ")").replace("\\", "").strip("^$")

    out = [["phase 7", "account, subscription, deletion", en, ar, ""] for en, ar in arabic_account.TEXT.items()]
    out += [["phase 7", "account, with a figure or name", plain(p), ar, ""] for p, ar in arabic_account.PATTERNS]
    for kind, *both in [("title", *privacy.TITLE), ("description", *privacy.DESC), *privacy.BLOCKS]:
        en, ar = (": ".join(x) if isinstance(x, tuple) else x for x in both)
        out.append(["phases 2 to 6", "privacy page (also for the legal check)", en, ar, ""])
    out += [["before phase 2", "front page and sign-in", en, ar, ""] for en, ar in arabic.TEXT.items() if en not in arabic_account.TEXT]
    out += [["before phase 2", "front page, with a figure or name", plain(p.pattern), ar, ""] for p, ar in arabic.PATTERNS if ar not in {a for _, a in arabic_account.PATTERNS}]
    return out


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("hub", "account"):
        sys.exit(__doc__)
    found = {"hub": hub, "account": account}[sys.argv[1]]()
    with open(sys.argv[2], "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([HEAD, *([i, *r, ""] for i, r in enumerate(found, 1))])
    print(len(found), "strings")
