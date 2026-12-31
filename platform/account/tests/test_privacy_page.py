"""The privacy page says what the code does (audit C13, C22), and says the same in English and Arabic."""
import re
from html import unescape
from pathlib import Path

from app import arabic, privacy
from app.config import Settings

ROOT = Path(__file__).resolve().parents[3]
FULL = dict(business_name="Sample Studio Ltd", contact_email="support@sample-firm.example", business_country="United Arab Emirates")


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def words(t):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<style>.*?</style>", "", t, flags=re.S))))


def pair(b):
    return (" ".join(b[1]), " ".join(b[2])) if isinstance(b[1], tuple) else (b[1], b[2])


def test_english_and_arabic_say_the_same():
    for b in privacy.BLOCKS:
        en, ar = pair(b)
        assert isinstance(b[1], tuple) == isinstance(b[2], tuple) == (b[0] == "li"), en
        assert re.search(r"[\u0600-\u06ff]", ar) or b[0] == "li", en
        assert not re.search(r"[\u0600-\u06ff]", en), en
        for what in (r"\{\w+\}", r"`[^`]+`", r"\d+"):          # settings, code words and figures: the same ones in both
            assert sorted(re.findall(what, en)) == sorted(re.findall(what, ar)), (what, en)
        names = r"ArchiTwin Concept|ArchiTwin Hub|OpenStreetMap|Nominatim|Overpass|Open-Meteo|Paddle|Google|Microsoft|Facebook|GitHub|Oracle Cloud|Revit"
        assert set(re.findall(names, en)) == set(re.findall(names, ar)), en


def test_both_pages(make_client):
    with make_client(**FULL) as c:
        arabic.missing.clear()
        en, ar = c.get("/privacy"), c.get("/privacy?lang=ar")
        assert en.status_code == ar.status_code == 200 and not arabic.missing, arabic.missing
        assert '<html lang="en">' in en.text and '<html lang="ar" dir="rtl">' in ar.text
        for t in (en.text, ar.text):
            assert not re.search(r"[\ue000-\ue0ff]|\{\w+\}|<script|To be completed", t)
            assert t.count("<h2") == 9 and t.count("<li>") == sum(b[0] == "li" for b in privacy.BLOCKS)
            assert 'id="delete"' in t and 'id="maps"' in t and "support@sample-firm.example" in t and "Sample Studio Ltd" in t
        assert 'href="/privacy?lang=ar" hreflang="ar"' in en.text and 'href="/privacy" hreflang="en"' in ar.text
        assert 'href="/privacy?lang=ar#delete"' in ar.text and 'href="/privacy?lang=ar"' in c.get("/login?lang=ar&next=%2F").text
        assert re.findall(r"\d+", words(re.search(r"<main.*?</main>", en.text, re.S)[0])) and "Draft:" in en.text and "مسودة" in ar.text


def test_what_must_be_said(make_client):
    with make_client(**FULL) as c:
        t = words(c.get("/privacy").text)
    for part in ("Your browser loads them directly, so OpenStreetMap sees your IP address", "from our server to Nominatim", "by our server from the Overpass servers", "by our server from Open-Meteo",
                 "public to anyone who has the address", "read the whole project with its money figures", "copy it into their own account", "If you let them edit, they can also change it", "Trash", "Earlier versions", "rea_session", "rea_device", "rea_login", "session_id",
                 "Oracle Cloud", "Merchant of Record", "no analytics", "What you wrote in other people's projects", "their records and files are removed at once", "Backups",
                 "While a subscription runs, the account cannot be deleted", "Nothing is deleted until you type the word", "a keyed hash of your sign-in provider and your identifier", "your Paddle customer number and subscription number", "Names that you or others typed into a text"):
        assert part in t, part
    for untrue in ("for your account only", "isolated space", "anonymis", "anti-abuse", "AI Render", "not yet removed", "A record without your name"):         # said before, or planned but not built
        assert untrue not in t, untrue


def test_figures_match_the_code():
    f, main, share = privacy.FACTS, read("platform/account/app/main.py"), read("backend/app/api/share.py")
    assert f"BIND_COOKIE, bind, max_age={f['login_minutes'] * 60}" in main and f"max_age={f['device_years']} * 365 * 86400" in main
    assert f"MAX_DAYS = {f['hub_link_days']}\n" in share
    assert f'"MT_SESSION_EXPIRY_HOURS", "{f["hub_hours"]}"' in read("backend/app/auth.py")
    assert f"At most every {f['revit_hours']} hours" in read("platform/rea-revit/REA.Revit/ReaUpdater.cs")
    kept = read("platform/deploy/backup-server.sh")
    assert f"Kept: {f['backup_nights']} daily backups, the last {f['backup_full']} full copies, and the last {f['backup_update']} made before an update" in kept
    s = Settings()
    assert (s.session_days, s.session_max_days) == (30, 90)
    for name in ("rea_session", "rea_device", "rea_login"):
        assert f'"{name}"' in main
    assert set(re.findall(r'set_cookie\((?:key=)?"?(\w+)', main + read("backend/app/api/auth.py") + share)) == {"BIND_COOKIE", "SESSION_COOKIE", "DEVICE_COOKIE", "session_id"}, "a new cookie belongs on the privacy page"


def test_what_is_said_about_the_hub_is_so():
    account, projects, erase = read("backend/app/api/account.py"), read("backend/app/api/projects.py"), read("backend/app/erase.py")
    assert "erase.erase_user" in account and "erase_project(db, project, files=hosted())" in projects and "rmtree" in erase and 'GONE = "deleted user"' in erase, "sections 4 and 8"
    for f in ("docker-compose.yml", "docker-compose.small.yml", "docker-compose.ghcr.yml"):
        twin = read(f"platform/deploy/{f}").split("\n  twin:")[1]
        assert not re.search(r"env_file|ANTHROPIC|OPENAI|GOOGLE_API|LLM_PROVIDER", twin), f"{f}: an AI provider may be connected: change section 5"


def test_deleting_an_account_leaves_what_the_page_says(make_client):
    """What is removed and what stays, row by row, is tried out in test_subscription_and_deletion.py. This ties the words to the code."""
    from app import db
    service = read("platform/account/app/service.py")
    part = service[service.index("def erase_account"):service.index("def subscription_state")]
    assert "(Identity, WebSession, Ledger, Audit)" in part and "db.delete(user)" in part
    stays = {c.name for c in db.ClosedAccount.__table__.columns}
    assert stays == {"user_id", "paddle_customer_id", "sub_id", "closed_at"}, "more or less is kept now: change section 8"
    assert {c.name for c in db.PastGrant.__table__.columns} == {"hash", "created_at"}
    marks = service[service.index("def _grant_marks"):service.index("def had_free_before")]
    assert "keyed_hash(s.service_key" in marks and "i.provider" in marks and "i.subject" in marks and "email" not in marks
    tables = set(db.Base.metadata.tables)
    assert tables == {"users", "identities", "sessions", "login_requests", "free_grants", "past_grants", "closed_accounts", "ledger", "audit", "webhook_events"}, f"a new table belongs on the privacy page: {tables}"
