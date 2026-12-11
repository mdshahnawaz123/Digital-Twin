"""Monthly and yearly plans: the yearly plan is sold only when it has a Paddle price and a shown price."""
from tests.conftest import sign_in


def _txn_prices(fake):
    return [x[2]["items"][0]["price_id"] for x in fake.paddle_calls if x[1].endswith("/transactions")]


def test_yearly_checkout_uses_the_yearly_price(make_client, fake):
    with make_client(paddle_price_id_yearly="pri_yearly", plan_price="10", plan_price_yearly="100", plan_currency="USD") as c:
        sign_in(c, fake)
        home = c.get("/").text
        assert "Subscribe monthly (10 USD a month)" in home and "Subscribe yearly (100 USD a year)" in home
        r = c.get("/billing/subscribe?plan=yearly", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == fake.paddle_checkout
        r = c.get("/billing/subscribe", follow_redirects=False)
        assert r.status_code == 303
        assert _txn_prices(fake) == ["pri_yearly", "pri_monthly"]
        txn = [x for x in fake.paddle_calls if x[1].endswith("/transactions")][0]
        assert txn[2]["custom_data"]["plan"] == "yearly"


def test_yearly_not_sold_without_its_price(make_client, fake):
    with make_client(plan_price="10", plan_price_yearly="100", plan_currency="USD") as c:  # no yearly Paddle price
        sign_in(c, fake)
        assert "Subscribe yearly" not in c.get("/").text
        r = c.get("/billing/subscribe?plan=yearly", follow_redirects=False)
        assert r.status_code == 503 and "yearly plan is not available" in r.text
        assert _txn_prices(fake) == []


def test_unknown_plan_falls_back_to_monthly(make_client, fake):
    with make_client() as c:
        sign_in(c, fake)
        assert c.get("/billing/subscribe?plan=lifetime", follow_redirects=False).status_code == 303
        assert _txn_prices(fake) == ["pri_monthly"]


def test_signed_out_yearly_returns_to_yearly_after_sign_in(make_client):
    with make_client(paddle_price_id_yearly="pri_yearly", plan_price_yearly="100") as c:
        r = c.get("/billing/subscribe?plan=yearly", follow_redirects=False)
        assert r.status_code in (302, 303) and "plan%3Dyearly" in r.headers["location"]


def test_pricing_and_terms_show_both_plans(make_client):
    with make_client(business_name="BIM Digital Design", business_country="India", contact_email="help@sample-firm.example",
                     plan_price="10", plan_price_yearly="100", plan_currency="USD", refund_days=15) as c:
        pricing = c.get("/pricing").text
        assert "10 USD" in pricing and "100 USD" in pricing and "Yearly Subscription" in pricing
        assert "2 months free compared with monthly" in pricing
        terms = c.get("/terms").text
        assert "10 USD per month" in terms and "100 USD per year" in terms and "BIM Digital Design" in terms and "India" in terms
        assert "15 days" in c.get("/refund-policy").text


def test_pricing_without_yearly_has_one_paid_card(make_client):
    with make_client(plan_price="10", plan_currency="USD") as c:
        pricing = c.get("/pricing").text
        assert "Yearly Subscription" not in pricing and "10 USD" in pricing
        assert "per year" not in c.get("/terms").text


def test_checkout_page_opens_paddle_js_with_a_strict_policy(make_client):
    with make_client(paddle_client_token="test_0123456789abcdef0123") as c:
        r = c.get("/billing/checkout?_ptxn=txn_123")
        assert r.status_code == 200
        assert "https://cdn.paddle.com/paddle/v2/paddle.js" in r.text and "test_0123456789abcdef0123" in r.text
        assert '"sandbox": true' in r.text and "/billing/done" in r.text
        csp = r.headers["content-security-policy"]
        assert "script-src 'nonce-" in csp and "https://cdn.paddle.com" in csp and "sandbox-buy.paddle.com" in csp
        nonce = csp.split("'nonce-")[1].split("'")[0]
        assert r.text.count(f'nonce="{nonce}"') == 2
        # other pages keep the strict policy without scripts
        assert "script-src" not in c.get("/pricing").headers["content-security-policy"]


def test_checkout_page_without_client_token_says_not_set_up(make_client):
    with make_client() as c:
        assert c.get("/billing/checkout").status_code == 503
