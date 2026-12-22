"""Free, Pro and Firm plans on the pricing page; the front page leads with one job and offers a done-for-you study."""


def test_pricing_shows_free_pro_and_firm(make_client):
    with make_client(plan_price="39", plan_price_yearly="390", plan_price_firm="99", plan_currency="USD",
                     contact_email="help@sample-firm.example") as c:
        p = c.get("/pricing").text
        assert "<h2>Free</h2>" in p and "<h2>Pro</h2>" in p and "<h2>Firm</h2>" in p
        assert "39 USD" in p and "390 USD" in p and "2 months free compared with monthly" in p
        assert "99 USD" in p and "per user per month" in p and "3 users or more" in p
        assert "mailto:help@sample-firm.example?subject=Firm%20plan" in p
        assert "mailto:help@sample-firm.example?subject=Feasibility%20study%20request" in p
        assert "IFC model upload" in p  # what uses a credit is still explained


def test_firm_card_hidden_until_its_price_is_set(make_client):
    with make_client(plan_price="39", plan_currency="USD") as c:
        p = c.get("/pricing").text
        assert "<h2>Firm</h2>" not in p and "<h2>Pro</h2>" in p


def test_firm_min_users_is_configurable(make_client):
    with make_client(plan_price="39", plan_price_firm="99", plan_currency="USD", firm_min_users=5) as c:
        assert "5 users or more" in c.get("/pricing").text


def test_landing_leads_with_one_job_and_offers_a_study(make_client):
    with make_client(plan_price="39", plan_price_firm="99", plan_currency="USD", contact_email="help@sample-firm.example") as c:
        t = c.get("/").text
        assert "Know what a Dubai plot is worth and what fits on it." in t
        assert "Start free with 500 credits" in t
        assert "Get a study done for you" in t and "mailto:help@sample-firm.example?subject=Feasibility%20study%20request" in t
        assert "39 USD a month" in t and "99 USD per user a month" in t and "For 3 users or more" in t
        assert "A licensed consultant must confirm" in t and "Sample project, sample figures" in t  # honest about what the figures are
        assert "/login?next=https%3A%2F%2Fspacio.example.com%2F" in t     # straight to the sample project after sign-up
        assert 'href="/pricing"' in t.split("</header>")[0]


def test_landing_without_contact_email_points_to_contact_page(make_client):
    with make_client(contact_email=None) as c:
        t = c.get("/").text
        assert 'href="/contact">Get a study done for you' in t
