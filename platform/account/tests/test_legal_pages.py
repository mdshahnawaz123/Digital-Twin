"""T-017: Public legal, pricing and contact pages required for Paddle domain approval and OAuth consent screens."""
from __future__ import annotations

import re

from tests.conftest import sign_in

PUBLIC_PAGES = ("/pricing", "/terms", "/refund-policy", "/privacy", "/contact")
LEGAL_PAGES = ("/terms", "/refund-policy", "/privacy")
FOOTER_PATHS = ('href="/pricing"', 'href="/terms"', 'href="/refund-policy"', 'href="/privacy"', 'href="/contact"')
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def _assert_security_headers(resp):
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert resp.headers.get("x-frame-options") == "DENY"
    assert resp.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert "default-src 'none'" in resp.headers.get("content-security-policy", "")
    assert "strict-transport-security" in resp.headers
    assert "<script" not in resp.text.lower()


def test_public_pages_return_200_with_security_headers(client):
    for path in PUBLIC_PAGES:
        r = client.get(path)
        assert r.status_code == 200, (path, r.status_code)
        _assert_security_headers(r)


def test_footer_links_on_every_account_page_and_pricing_in_landing_header(client, fake):
    # Landing page (unauthenticated)
    r_land = client.get("/")
    assert r_land.status_code == 200
    header_html = r_land.text.split("</header>")[0]
    assert 'href="/pricing"' in header_html
    for link in FOOTER_PATHS:
        assert link in r_land.text

    # Sign-in page
    r_login = client.get("/login")
    assert r_login.status_code == 200
    for link in FOOTER_PATHS:
        assert link in r_login.text

    # Message page
    r_msg = client.get("/billing/done")
    assert r_msg.status_code == 200
    for link in FOOTER_PATHS:
        assert link in r_msg.text

    # Public legal/pricing/contact pages
    for path in PUBLIC_PAGES:
        r = client.get(path)
        for link in FOOTER_PATHS:
            assert link in r.text, (path, link)

    # Home page (signed in)
    sign_in(client, fake)
    r_home = client.get("/")
    assert r_home.status_code == 200
    for link in FOOTER_PATHS:
        assert link in r_home.text


def test_missing_settings_show_tbc_and_healthz_reports_incomplete(make_client):
    with make_client() as c:
        hz = c.get("/healthz")
        assert hz.status_code == 200
        assert hz.json() == {"ok": True, "legal_pages_complete": False}

        for path in PUBLIC_PAGES:
            r = c.get(path)
            assert "To be completed by the owner" in r.text, path
            # No email address may appear when CONTACT_EMAIL is unset
            assert EMAIL_RE.findall(r.text) == [], (path, EMAIL_RE.findall(r.text))

        # Landing and login also must not leak any hard-coded email address
        for path in ("/", "/login", "/billing/done"):
            r = c.get(path)
            assert EMAIL_RE.findall(r.text) == [], (path, EMAIL_RE.findall(r.text))


def test_complete_settings_populate_pages_and_healthz_complete(make_client):
    sample_email = "support@sample-firm.example"
    with make_client(
        business_name="Sample Studio Ltd",
        contact_email=sample_email,
        business_country="United Arab Emirates",
        plan_price="29",
        plan_currency="USD",
        refund_days=14,
        legal_reviewed=False,
    ) as c:
        hz = c.get("/healthz")
        assert hz.status_code == 200
        assert hz.json() == {"ok": True, "legal_pages_complete": True}

        for path in PUBLIC_PAGES:
            r = c.get(path)
            assert "To be completed by the owner" not in r.text, path
            # Any email present must be strictly CONTACT_EMAIL
            found_emails = set(EMAIL_RE.findall(r.text))
            assert found_emails <= {sample_email}, (path, found_emails)

        # Draft note appears on legal pages while legal_reviewed is False
        for path in LEGAL_PAGES:
            assert "Draft: to be reviewed before taking payments." in c.get(path).text

        # Paddle merchant-of-record & buyer terms link on Terms and Refund
        for path in ("/terms", "/refund-policy"):
            txt = c.get(path).text
            assert "Merchant of Record" in txt
            assert "https://www.paddle.com/legal/invoiced-consumer-terms" in txt

        # Business name in Terms, refund window in Refund, price in Pricing, email in Contact
        assert "Sample Studio Ltd" in c.get("/terms").text
        assert "14 days" in c.get("/refund-policy").text
        pricing_txt = c.get("/pricing").text
        assert "29 USD" in pricing_txt
        assert "500 free credits" in pricing_txt
        assert "IFC model upload" in pricing_txt and "BOQ export" in pricing_txt and "GIS export" in pricing_txt
        assert sample_email in c.get("/contact").text

        # Privacy page describes real stored data & deletion
        priv_txt = c.get("/privacy").text
        assert "SHA-256 hash" in priv_txt
        assert "Credit ledger" in priv_txt
        assert "never reach our servers" in priv_txt
        assert "Delete my account" in priv_txt
        assert "/internal/delete-user" in priv_txt


def test_legal_reviewed_hides_draft_banner(make_client):
    with make_client(
        business_name="Sample Studio Ltd",
        contact_email="support@sample-firm.example",
        business_country="United Arab Emirates",
        plan_price="29",
        plan_currency="USD",
        refund_days=14,
        legal_reviewed=True,
    ) as c:
        for path in LEGAL_PAGES:
            assert "Draft: to be reviewed before taking payments." not in c.get(path).text
