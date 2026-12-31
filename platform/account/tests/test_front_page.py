"""The public pages: only the app's own sample pictures, no claims we cannot back, found by search engines; and the way
from "credits used up" to the plans."""
import re
from pathlib import Path

import httpx

from app.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient
from tests.conftest import ACCOUNT, SERVICE_KEY, internal, make_settings, sign_in

PRICES = dict(plan_price="39", plan_price_yearly="390", plan_price_firm="99", plan_currency="USD", paddle_price_id_yearly="pri_yearly")
SITE = Path(__file__).resolve().parents[1] / "app" / "static" / "site"


def test_no_claims_without_proof(make_client):
    with make_client(**PRICES) as c:
        for path in ("/", "/sample-report", "/pricing"):
            t = re.sub(r"<style>.*?</style>", "", c.get(path).text, flags=re.S).lower()
            for word in ("testimonial", "trusted by", "customers", "code approved", "code-approved", "accuracy", "accurate", "guarantee", "better than", "testfit", "autodesk forma", "archistar", "<script"):
                assert word not in t, (path, word)


def test_every_picture_exists_is_small_and_is_described(make_client):
    with make_client(**PRICES) as c:
        for path in ("/", "/sample-report"):
            t = c.get(path).text
            for tag in re.findall(r"<img [^>]+>", t):
                assert re.search(r'alt="[^"]{20,}"', tag) and 'width="' in tag and 'height="' in tag, tag
            for name in set(re.findall(r'/media/([a-z0-9.\-]+)', t)):
                r = c.get("/media/" + name)
                assert r.status_code == 200 and len(r.content) < (700_000 if name.endswith(".pdf") else 260_000), name      # the PDF is a download, not part of the page
        assert c.get("/media/sample-report.pdf").content[:5] == b"%PDF-"
        assert c.get("/media/site").status_code == 404 and c.get("/media/og.png").status_code == 404
    first_view = sum((SITE / n).stat().st_size for n in ("money.webp",))
    assert first_view < 120_000


def test_sample_report_is_labelled(client):
    t = client.get("/sample-report").text
    assert "The plot and the prices are invented" in t and "licensed consultant must confirm" in t
    assert t.count("/media/report-") == 12       # six pages, each a picture and a link to it


def test_search_engines(make_client):
    with make_client(**PRICES) as c:
        robots, sitemap = c.get("/robots.txt"), c.get("/sitemap.xml")
        assert robots.headers["content-type"].startswith("text/plain") and f"Sitemap: {ACCOUNT}/sitemap.xml" in robots.text
        assert "Disallow: /login" not in robots.text and "Disallow: /billing/" in robots.text
        urls = re.findall(r"<loc>([^<]+)</loc>", sitemap.text)
        assert ACCOUNT + "/" in urls and ACCOUNT + "/sample-report" in urls
        for u in urls:
            r = c.get(u)
            assert r.status_code == 200 and 'name="robots"' not in r.text, u
        titles = set()
        for path in ("/", "/sample-report", "/pricing"):
            t = c.get(path).text
            assert f'<link rel="canonical" href="{ACCOUNT}{path}">' in t
            assert f'property="og:image" content="{ACCOUNT}/media/og.jpg"' in t
            d = re.search(r'<meta name="description" content="([^"]+)"', t).group(1)
            assert 80 < len(d) <= 165, (path, len(d))
            titles.add(re.search(r"<title>([^<]+)</title>", t).group(1))
        assert len(titles) == 3
        assert c.get("/media/og.jpg").headers["content-type"] == "image/jpeg"
        for private in ("/login", "/billing/done"):
            assert '<meta name="robots" content="noindex">' in c.get(private).text


def test_signed_in_home_is_not_indexed(client, fake):
    sign_in(client, fake)
    assert 'content="noindex"' in client.get("/").text


def test_pricing_speaks_to_the_person(make_client, fake):
    with make_client(free_credits=1, **PRICES) as c:
        assert "Sign in to subscribe monthly" in c.get("/pricing").text
        _, tok = sign_in(c, fake)
        t = c.get("/pricing").text
        assert "You have 1 credit left." in t and 'href="/billing/subscribe">Subscribe monthly' in t and "Sign in to" not in t and "Your account" in t
        r = internal(c, "/internal/usage", {"token": tok, "app": "spacio", "action": "export ifc", "request_id": "req-000001"})
        assert r.status_code == 200
        assert "Your free credits are used up" in c.get("/pricing").text
        assert 'href="/pricing">See plans' in c.get("/").text
        r = c.get("/subscribe", follow_redirects=False)     # REA Spacio's fallback address
        assert r.status_code == 303 and r.headers["location"] == "/pricing"


def test_no_subscribe_button_with_an_active_subscription(make_client, fake):
    from app import pages
    st = {"subscription": {"active": True}, "credits": 0}
    t = pages.pricing_page(make_settings(**PRICES), st)
    assert "Your subscription is active" in t and "/billing/subscribe" not in t


def _delete(answer):
    """Delete an account; the apps answer like REA Spacio does (403 for any Host but its public one)."""
    hosts = []

    def handler(req: httpx.Request) -> httpx.Response:
        hosts.append(req.headers["host"])
        return httpx.Response(answer(req.headers["host"]), json={})
    from app.config import Provider
    s = Settings(base_url="http://account.rea.test:8080", app_origins=("http://spacio.rea.test:8081", "http://twin.rea.test:8811"),
                 app_internal_urls=("http://spacio:8080", "http://twin:8000"), cookie_domain=".rea.test", database_url="sqlite://", service_key=SERVICE_KEY,
                 providers={"fake": Provider("a", "b")}, rate_limit_per_min=0, test_fake_oauth=True)
    with TestClient(create_app(s, http=httpx.AsyncClient(transport=httpx.MockTransport(handler))), base_url=s.base_url) as c:
        t = c.get("/login?next=%2F").text
        t = c.get(re.search(r'href="(/auth/login/fake\?req=[^"]+)"', t).group(1)).text
        assert 'href="/account/delete"' in t and 'action="/account/delete"' not in t       # asks on a page of its own
        ask = c.get("/account/delete")
        hosts.clear()
        return hosts, ask.text, c.post("/account/delete", data={"csrf": re.search(r'name="csrf" value="([^"]+)"', t).group(1), "confirm": "DELETE"}).text


def test_account_deletion_reaches_the_apps_by_their_public_name():
    hosts, ask, page = _delete(lambda h: 200 if h.endswith((".rea.test:8081", ".rea.test:8811")) else 403)
    assert hosts == ["spacio.rea.test:8081", "twin.rea.test:8811"]
    assert "cannot be undone" in ask and "Your account and your data in both apps were deleted" in page


def test_account_deletion_says_when_projects_are_left():
    _, ask, page = _delete(lambda h: 500)
    assert "nothing can be deleted now" in ask and 'name="confirm"' not in ask and "nothing was deleted" in page
