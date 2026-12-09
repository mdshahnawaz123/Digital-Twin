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

Run the tests: `pip install -r requirements-dev.txt && python -m pytest -q` (21 tests; the providers and Paddle are
stood in for).

Settings: `.env.example`. Deployment of the whole platform: `../deploy/README.md`.
