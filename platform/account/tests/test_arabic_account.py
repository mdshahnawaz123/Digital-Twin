"""Phase 7: every page of a signed-in person speaks Arabic when it is asked to: complete, right to left, with the same figures, forms and
addresses as in English, and the way on stays in Arabic."""
import ast
import re
from html import unescape
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from app import arabic, pages
from tests.conftest import ACCOUNT, SPACIO, sign_in
from tests.test_subscription_and_deletion import ANA, APPS, YEARLY, box, me, tell  # noqa: F401 - box is a fixture

AR = re.compile(r"[\u0600-\u06ff]")


def clean(t):
    return re.sub(r"<style>.*?</style>", "", t, flags=re.S)


def words(t):
    """What a person reads: without pictures, names of people and projects, and technical names."""
    t = re.sub(r"<svg.*?</svg>|<bdi>.*?</bdi>|<title>.*?</title>", " ", clean(t), flags=re.S)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", t)))


def both(c, path, method="get", **kw):
    """The same page in English and Arabic."""
    arabic.missing.clear()
    sep = "&" if "?" in path else "?"
    en, ar = getattr(c, method)(path, **kw), getattr(c, method)(path + sep + "lang=ar", **kw)
    assert en.status_code == ar.status_code, (en.status_code, ar.status_code, ar.text[-400:])
    assert not arabic.missing, arabic.missing
    assert '<html lang="ar" dir="rtl">' in ar.text and '<html lang="en">' in en.text
    left = re.findall(r"[A-Za-z]{3,}", re.sub(r"ArchiTwin(?: Concept| Hub)?|Paddle|DELETE|English|IFC|DXF|Excel|PDF|XLSX|COBie|Revit|REA for|BIM|GIS|ArcGIS|CAD|DBC|IBC|NRM1|ACC|BOQ|USD|ZIP|Autodesk Construction Cloud|ArcGIS", "", words(ar.text)))
    assert not left, left
    figures = lambda t: sorted(re.findall(r"\d+", words(re.sub(r'<div class="launch2">.*?</section>(?=\n<section class="acct")', "", t, flags=re.S))))         # not the cards about the apps
    assert figures(en.text) == figures(ar.text), "the same figures"
    here = lambda t: [re.sub(r"[?&]$", "", re.sub(r"lang=ar&?", "", unquote(unescape(u))).replace("?#", "#")).replace("?&", "?") for u in re.findall(r'(?:href|action)="([^"]+)"(?! hreflang)', clean(t))]
    assert sorted(set(here(en.text))) == sorted(set(here(ar.text))), "the same addresses"
    return en.text, ar.text


def test_every_state_of_the_home_page(box, fake):
    with box(**YEARLY) as c:
        sign_in(c, fake, "google", ANA)
        _en, ar = both(c, "/")
        assert "رصيدك" in ar or "الرصيد" in ar and "Ana Private" in ar and 'href="/account/delete?lang=ar"' in ar and '<a class="nav-link" href="/" hreflang="en"' in ar
        c.get("/billing/subscribe", follow_redirects=False)
        _en, ar = both(c, "/")
        assert "لم يكتمل الدفع" in ar
        sub = fake.paddle.pay()
        assert tell(c, "subscription.created", sub).status_code == 200
        for change, say in ((lambda: sub, "الاشتراك سارٍ"), (lambda: fake.paddle.change(sub["id"], status="past_due"), "لم تنجح الدفعة"), (lambda: fake.paddle.change(sub["id"], status="paused"), "متوقف مؤقتاً"),
                            (lambda: fake.paddle.change(sub["id"], status="active"), "سارٍ"), (lambda: fake.paddle.cancel_at_end(sub["id"]), "ينتهي الاشتراك في"), (lambda: fake.paddle.end(sub["id"]), "انتهى الاشتراك")):
            assert tell(c, "subscription.updated", change()).status_code == 200
            assert say in both(c, "/")[1], say


def test_deleting_from_the_first_page_to_the_last(box, fake):
    with box(**YEARLY) as c:
        sign_in(c, fake, "google", ANA)
        c.get("/billing/subscribe", follow_redirects=False)
        sub = fake.paddle.pay()
        tell(c, "subscription.created", sub)
        assert "ألغِ الاشتراك أولاً" in both(c, "/account/delete")[1]
        tell(c, "subscription.updated", fake.paddle.cancel_at_end(sub["id"]))
        assert "اشتراكك لا يزال قائماً" in both(c, "/account/delete")[1]
        fake.paddle.down = True
        assert "تعذر التحقق من اشتراكك" in both(c, "/account/delete")[1]
        fake.paddle.down = False
        tell(c, "subscription.canceled", fake.paddle.end(sub["id"]))
        en, ar = both(c, "/account/delete")
        assert 'action="/account/delete?lang=ar"' in ar and "«حذف»" in ar and 'href="/privacy?lang=ar#delete"' in ar
        assert 'href="/account/delete?lang=ar" hreflang="ar"' in en and 'href="/account/delete" hreflang="en"' in ar
        csrf = re.search(r'name="csrf" value="([0-9a-f]+)"', ar).group(1)
        assert csrf == re.search(r'name="csrf" value="([0-9a-f]+)"', en).group(1)
        en, ar = both(c, "/account/delete", "post", data={"csrf": csrf, "confirm": "yes"})
        for t in (en, ar):          # the same page again, with the fault said and the cursor in the box
            assert 'role="alert"' in t and "autofocus" in t and 'aria-invalid="true"' in t and 'aria-describedby="confirm-no"' in t and 'id="confirm-no"' in t
        assert me(c)["user"]
        both(c, "/account/delete", "post", data={"csrf": "0" * 64, "confirm": "DELETE"})
        r = c.post("/account/delete?lang=ar", data={"csrf": csrf, "confirm": " حذف "})
        assert r.status_code == 200 and "حُذف الحساب" in r.text and 'href="/privacy?lang=ar#delete"' in r.text and "Max-Age=0" in r.headers["set-cookie"]
        assert c.get("/api/me").status_code == 401


def test_an_app_that_gives_no_answer(box, fake):
    with box() as c:
        sign_in(c, fake, "google", ANA)
        csrf = re.search(r'name="csrf" value="([0-9a-f]+)"', c.get("/").text).group(1)
        for answers in ([("ArchiTwin Concept", None), ("ArchiTwin Hub", {"counts": {"projects": 2}})], [("ArchiTwin Concept", None), ("ArchiTwin Hub", None)]):
            arabic.missing.clear()
            t = arabic.own_page(pages.delete_page("ArchiTwin", {"credits": 1}, csrf, answers, True, {}, "ar"), pages.BRAND)
            assert not arabic.missing and "لم يستجب" in t and "confirm" not in clean(t)


def test_the_way_on_stays_arabic(box, fake):
    with box(**YEARLY) as c:
        r = c.get("/account/delete?lang=ar", follow_redirects=False)
        q = parse_qs(urlsplit(r.headers["location"]).query)
        assert q == {"next": ["/account/delete?lang=ar"], "lang": ["ar"]}
        page = c.get(r.headers["location"])
        assert '<html lang="ar"' in page.text
        c.get("/login?lang=ar&next=" + SPACIO + "/")
        sign_in(c, fake, "google", ANA)
        assert c.get("/login?lang=ar&next=%2F", follow_redirects=False).headers["location"] == "/?lang=ar"
        out = c.get("/billing/subscribe?lang=ar", follow_redirects=False).headers["location"]
        assert out.startswith("https://pay.example.com/") and "lang" not in out, "the address of Paddle is left as it is"
        r = c.get("/billing/done?lang=ar")
        assert "lang=ar" in r.headers["refresh"] and "n=1" in r.headers["refresh"] and "في انتظار Paddle" in r.text


def test_names_are_never_translated(box, fake):
    """Somebody called Contact, or a project called Pricing, keeps the name."""
    with box() as c:
        sign_in(c, fake, "google", {**ANA, "name": "Contact"})
        assert "<bdi>Contact</bdi>" in c.get("/?lang=ar").text
    t = pages.delete_page("ArchiTwin", {"credits": 1}, "c", [("ArchiTwin Concept", {"counts": {"projects": 1}, "shared": [{"name": "Pricing", "people": 1}, {"name": "<b>Back</b>", "people": 2}]})], False, {}, "ar")
    out = arabic.own_page(t, pages.BRAND)
    assert "<bdi>Pricing</bdi>" in out and "<bdi>&lt;b&gt;Back&lt;/b&gt;</bdi>" in out


@pytest.mark.parametrize("file", ["main.py", "billing.py"])
def test_every_message_in_the_code_has_its_arabic(file):
    """Read from the code itself, so that a new message cannot be forgotten. In a text with a value the value is a name, a day or a figure."""
    tree = ast.parse((Path(__file__).parents[1] / "app" / file).read_text(encoding="utf-8"))
    sample = {"day": "30 January 2027", "e": "Nothing was charged.", "r": "500", "what": "answer", "spec": "Google"}

    def text(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            return [n.value]
        if isinstance(n, ast.JoinedStr):
            return ["".join(v.value if isinstance(v, ast.Constant) else str(next((sample[x.id] for x in ast.walk(v) if isinstance(x, ast.Name) and x.id in sample), "DELETE" if "DELETE" in ast.dump(v) else "ArchiTwin Hub and ArchiTwin Concept")) for v in n.values)]
        if isinstance(n, ast.IfExp):
            return text(n.body) + text(n.orelse)
        if isinstance(n, ast.BinOp):
            return [a + b for a in text(n.left) for b in text(n.right)]
        if isinstance(n, ast.Tuple):
            return text(n.elts[0])
        return []
    found = 0
    for call in ast.walk(tree):
        name = getattr(getattr(call, "func", None), "attr", None) or getattr(getattr(call, "func", None), "id", None)
        if isinstance(call, ast.Call) and name in ("note", "message", "BillingError"):
            for arg in call.args[:3]:
                for one in text(arg):
                    if len(one) > 3:
                        arabic.missing.clear()
                        assert AR.search(arabic.text(one)) and not arabic.missing, one
                        found += 1
    assert found > (30 if file == "main.py" else 5)


def test_signing_in_that_does_not_work_is_said_in_arabic(make_client, fake):
    with make_client() as c:
        for lang in ("ar", "en"):
            page = c.get(f"/login?lang={lang}").text
            rid = re.search(r"/auth/login/google\?req=([\w\-]+)", page).group(1)
            state = parse_qs(urlsplit(c.get(f"/auth/login/google?req={rid}", follow_redirects=False).headers["location"]).query)["state"][0]
            t = c.get(f"/auth/callback/google?state={state}&error=access_denied")
            assert t.status_code == 400 and ("أُلغي تسجيل الدخول" in t.text) == (lang == "ar") and ('href="/login?lang=ar"' in t.text) == (lang == "ar"), t.text[-600:]
