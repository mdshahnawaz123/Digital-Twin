# REA account service

One account for REA Spacio and Masterplan Twin (web versions):
- **Sign-in:** Google (Gmail), Microsoft, Facebook or GitHub. No passwords.
- **Free credits:** 500, once per sign-in; at most 2 accounts per browser get them. Prices, plans and limits: `app/plans.py` and the settings.
- **Credits:** 1 per heavy action in either app.
- **Subscription:** one monthly Paddle plan covers both apps. Card details never reach REA.
- **Account page:** plan, manage subscription, sign out, delete the account.
- **Admin:** user list, credits, disable accounts.

The apps check sessions and spend credits server to server (`/internal/session`, `/internal/usage`) with
`SERVICE_KEY`. Browsers never see it.

**Subscription states** (`app/service.py`): none, active, ending (cancelled, runs until its last day), past_due (a payment failed), paused,
ended. Paddle's messages change them; when a message is late or lost, the service asks Paddle itself. A message is marked as done only
together with what it changed, so Paddle's next try can repair a failure, and a repeated one changes nothing.

**Arabic**: `?lang=ar` on `/`, `/privacy`, `/account/delete`, `/billing/*` and `/logout`; the apps add it when they are used in Arabic. Texts:
`app/arabic.py`, `app/arabic_account.py`, `app/privacy.py`. A text without Arabic stays English and makes a test fail. Plans, Terms, Refunds
and Contact are English. For the reviewer: `docs/ARABIC_REVIEW.md`.

**Deleting an account** (`/account/delete`):
1. Refused while Paddle could charge: a running subscription, also a cancelled one before its last day, or Paddle gives no answer.
2. The page asks both apps what would go (`/internal/account-summary`), names the projects other people lose, and offers a copy (ZIP).
3. The word DELETE is typed. The account is closed, both apps delete (`/internal/delete-user`), and only then the account goes. When an app
   gives no answer the account stays closed and the page lets the person finish.
4. What stays: `past_grants` (a keyed hash of provider and identifier, so that free credits are given once), `closed_accounts` (account
   number and Paddle numbers, so that a late payment is stopped) and the browser number without the account. The privacy page says so.
5. After going back to a backup of an app: `docker compose exec account python -m app.delete_again`.

Run the tests: `pip install -r requirements-dev.txt && python -m pytest -q` (the providers and Paddle are stood in for).

**Browser walk** (front page to test checkout, sign-out and account deletion, with REA Spacio running beside it; Paddle is
a stand-in, nothing is paid):
`PLAYWRIGHT_PATH=<folder with @playwright/test> SPACIO_DIR=<rea_spacio> node tests/browser/funnel_playwright.js`

**Front-page pictures and the sample report** come from the app's own sample project. After the Money screen or the report
changes, take them again: start the services with `KEEP=1` and the command above, then
`OUT=/tmp/pics node tests/browser/capture_pictures.js && python tests/browser/make_media.py /tmp/pics` (needs Pillow).
If the sample's figures change, update the picture descriptions and "16 homes" in `app/pages.py` (`landing`, `REPORT_ALT`).

**Subscriptions and deletion** with all three services, in a real browser; at the end every file is searched for the person who left:
`PLAYWRIGHT_PATH=<...> SPACIO_DIR=<rea_spacio> HUB_PYTHON=<python of the Hub> node tests/browser/deletion_playwright.js`

**To try by hand with a Paddle sandbox account** (never the live one), signed in as a test person:
1. Subscribe with Paddle's test card. The account page says Pro within a minute; no second checkout can be opened.
2. In the sandbox dashboard send one webhook again: the credits and the plan do not change.
3. Cancel at the end of the period: the page says the last day, and Delete my account is refused with that day.
4. Set a subscription to past due (the test card that is declined on renewal): the page and both apps ask for the card.
5. End it at once in the dashboard, then delete the account. In Paddle no subscription of this customer is left running.

Settings: `.env.example`. Deployment of the whole platform: `../deploy/README.md`.
