"""The front page and the sign-in page in Arabic: complete, the same prices and links as in English, and the way on is kept.
And what the public pages say about zero credits, outside services, help and deleting an account."""
import re

from app import arabic
from tests.conftest import SPACIO

PRICES = dict(plan_price="39", plan_price_yearly="390", plan_price_firm="99", plan_currency="USD", paddle_price_id_yearly="pri_yearly", contact_email="help@example.com")


def body(t):
    return re.sub(r"<style>.*?</style>", "", t, flags=re.S)


def test_nothing_is_left_in_english(make_client):
    with make_client(**PRICES) as c:
        arabic.missing.clear()
        front, door = c.get("/?lang=ar"), c.get("/login?lang=ar&next=" + SPACIO + "/")
        assert front.status_code == door.status_code == 200
        assert not arabic.missing, arabic.missing
        for t in (front.text, door.text):
            assert '<html lang="ar" dir="rtl">' in t and "<script" not in t
            assert ">English</a>" in t


def test_same_prices_links_and_pictures(make_client):
    with make_client(**PRICES) as c:
        en, ar = body(c.get("/").text), body(c.get("/?lang=ar").text)
        assert re.findall(r"\d+ USD", en) == re.findall(r"\d+ USD", ar) and len(re.findall(r"\d+ USD", en)) == 3
        assert re.findall(r'src="([^"]+)"', en) == re.findall(r'src="([^"]+)"', ar)
        links = lambda t: [u.replace("lang=ar&amp;", "") for u in re.findall(r'href="([^"]+)"', t) if "lang=ar" not in u.replace("lang=ar&amp;", "") and u != "/"]
        assert links(en) == links(ar)
        assert 'hreflang="ar"' in en and 'href="/?lang=ar"' in en and '<html lang="en">' in c.get("/").text


def test_language_keeps_the_way_on(make_client):
    with make_client() as c:
        for lang, other in (("ar", "en"), ("en", "ar")):
            t = c.get(f"/login?lang={lang}&next={SPACIO}/app.html").text
            href = re.search(r'<p class="lang"><a class="nav-link" href="([^"]+)"', t).group(1)
            assert f"lang={other}" in href and "app.html" in href
            assert len(re.findall(r"/auth/login/\w+\?req=", t)) == 4


def test_what_the_pages_answer(make_client):
    with make_client(**PRICES) as c:
        price, privacy, contact, front = (body(c.get(p).text) for p in ("/pricing", "/privacy", "/contact", "/"))
        assert "What happens at 0 credits" in price and "open, edit and save" in price
        for name in ("tile.openstreetmap.org", "Nominatim", "overpass-api.de", "overpass.kumi.systems", "Open-Meteo", "your IP address"):
            assert name in privacy, name
        assert 'id="delete"' in privacy and 'href="/privacy#delete"' in contact and "Delete your account" in front
        assert "mailto:help@example.com?subject=Help" in contact and "answer comes by email" in contact
        assert not re.search(r"within \d+|\d+ hours|working day", contact)
        assert "Villa architects:" in front and front.index("Architects:") < front.index("Villa architects:")


def test_no_credits_is_refused_and_nothing_is_taken(make_client, fake):
    """The sentence on the pricing page, checked: at 0 a heavy action is refused, and the count stays 0."""
    from tests.conftest import internal, sign_in
    with make_client(free_credits=1) as c:
        _, tok = sign_in(c, fake)
        use = lambda i: internal(c, "/internal/usage", {"token": tok, "app": "spacio", "action": "export ifc", "request_id": f"request-{i}"})
        assert use(1).status_code == 200
        r = use(2)
        assert r.status_code == 402 and r.json()["credits"] == 0
        assert internal(c, "/internal/session", {"token": tok}).json()["credits"] == 0
