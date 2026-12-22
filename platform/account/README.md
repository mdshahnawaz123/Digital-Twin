# REA account service

One account for REA Spacio and Masterplan Twin (web versions):
- **Sign-in:** Google (Gmail), Microsoft, Facebook or GitHub. No passwords.
- **Free credits:** 500, once per account; at most 2 accounts per browser get them.
- **Credits:** 1 per heavy action in either app.
- **Subscription:** one monthly Paddle plan covers both apps. Card details never reach REA.
- **Account page:** plan, manage subscription, sign out, delete the account. Deleting tells both apps to remove the
  person's cloud projects.
- **Admin:** user list, credits, disable accounts.

The apps check sessions and spend credits server to server (`/internal/session`, `/internal/usage`) with
`SERVICE_KEY`. Browsers never see it.

Run the tests: `pip install -r requirements-dev.txt && python -m pytest -q` (the providers and Paddle are stood in for).

**Browser walk** (front page to test checkout, sign-out and account deletion, with REA Spacio running beside it; Paddle is
a stand-in, nothing is paid):
`PLAYWRIGHT_PATH=<folder with @playwright/test> SPACIO_DIR=<rea_spacio> node tests/browser/funnel_playwright.js`

**Front-page pictures and the sample report** come from the app's own sample project. After the Money screen or the report
changes, take them again: start the services with `KEEP=1` and the command above, then
`OUT=/tmp/pics node tests/browser/capture_pictures.js && python tests/browser/make_media.py /tmp/pics` (needs Pillow).
If the sample's figures change, update the picture descriptions and "16 homes" in `app/pages.py` (`landing`, `REPORT_ALT`).

Settings: `.env.example`. Deployment of the whole platform: `../deploy/README.md`.
