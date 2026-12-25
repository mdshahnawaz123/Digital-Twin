# Putting REA Spacio and Masterplan Twin on the web

The local installs on the office PC stay as they are. This builds a **separate** public platform from the same code,
with an empty database. Never copy `data/`, model files or confidential projects  to it.

```
account.<your domain>   sign-in, credits, subscription
spacio.<your domain>    REA Spacio (web version)
twin.<your domain>      Masterplan Twin (web version)
```

## Free hosting: which option works

| Option | Cost | Fits these apps? |
|---|---|---|
| **Oracle Cloud "Always Free" Ubuntu VM** (Ampere A1, up to 4 cores, 24 GB RAM, 200 GB disk) | free (card needed for identity check only) | **Yes.** Runs this docker-compose unchanged, keeps files and the database on its disk, has the memory IFC processing needs. Recommended. |
| Render free web services | free | **Not for real users.** No disks on the free plan, so cloud projects and uploaded IFC files are wiped on every restart. Services sleep after 15 minutes idle (about 1 minute to wake). 512 MB RAM is too little for IFC models. Free Postgres expires after 30 days. Fine for a short demo of the account service only. |
| Koyeb / Hugging Face Spaces free | free | Same limits as Render: no persistent storage on the free plans. |
| Google Cloud Run free tier | free quota, card needed | Works with managed storage, but the setup is more involved and usage beyond the quota is billed. |

**Domain.** The shared sign-in needs the three apps on subdomains of one domain you control:
- **Free for testing:** a DuckDNS name such as `rea.duckdns.org`, giving `account.rea.duckdns.org` etc.
- **Before launch:** buy a real domain (about USD 10 a year). Google, Facebook and Paddle expect your own domain
  and website, and `.onrender.com`-style shared hostnames cannot share a sign-in cookie.

### Oracle Always Free in short
1. **Create the VM.** Sign up at cloud.oracle.com, then Compute → Create instance:
   - image Ubuntu 22.04 or 24.04;
   - shape VM.Standard.A1.Flex, 4 OCPU, 24 GB;
   - add your SSH key;
   - in the VCN security list, open ports 80 and 443.
2. **Name.** Point your domain (or DuckDNS name) and its `account.`, `spacio.` and `twin.` subdomains at the VM's
   public IP.
3. **Code.** Push `masterplan_twin` and `rea_spacio` to private GitHub repos, without `data/` (already
   git-ignored), and give the server read access with a deploy key.
4. **Install.** On the VM:
   `DOMAIN=… MT_REPO=… SPACIO_REPO=… bash masterplan_twin/platform/deploy/free-server-setup.sh`
   It installs Docker, opens only ports 22/80/443, creates `.env` with a random database password and
   `SERVICE_KEY`, and starts everything with HTTPS.
5. **Keys.** Add your sign-in app and Paddle keys to `.env`, then run `docker compose up -d`, and continue with steps
   5-7 below.

Oracle's free VMs are ARM (aarch64). The images used here are multi-architecture; if a Python package has no ARM
wheel the first build stops with a clear pip error. Tell me and I will adjust the Dockerfile.

## What only you can do
1. **Accounts.** Create these; each needs your own details, and the hosting and the domain cost money:
   - a server or cloud account;
   - a domain;
   - Paddle;
   - Google, Microsoft, Facebook and GitHub developer apps.
2. **Keys.** Paste the keys into `.env` on the server, never into code, chat or git.
3. **Legal pages.** Publish a privacy policy, terms and a refund policy on your website. Paddle, Google and Facebook
   check them before approving.

## Steps (one Linux server with Docker, e.g. a 4 GB VPS)
1. Point DNS `account.`, `spacio.` and `twin.` at the server's IP address.
2. Clone `masterplan_twin` and `rea_spacio` side by side.
3. In `masterplan_twin/platform/deploy`, set up the settings file:
   - `cp .env.example .env`;
   - fill in `.env`; `python ../account/tools/genkey.py` gives `SERVICE_KEY`.
4. Start everything: `docker compose up -d --build`. Caddy gets the HTTPS certificates automatically.
5. Set the sign-in redirect URL in each provider app to `https://account.<domain>/auth/callback/<provider>`.
6. In Paddle (sandbox first):
   - a product with a monthly price, whose ID goes in `PADDLE_PRICE_ID`;
   - a default payment link;
   - an API key (transactions, customers, customer portal);
   - a notification destination `https://account.<domain>/webhooks/paddle` with the subscription and transaction
     events, whose secret goes in `PADDLE_WEBHOOK_SECRET`.
7. Test:
   - sign in with each provider;
   - 500 credits appear;
   - run an analysis in Spacio and an export in Twin; the credits go down;
   - with a sandbox test card the subscription activates;
   - sign out of the account page signs out of both apps.
8. Switch Paddle to live (`PADDLE_ENV=live`, live keys) only after Paddle approves the account.

Managed alternative: the three Dockerfiles also run on Google Cloud Run / Azure Container Apps with managed Postgres.
REA Spacio and Masterplan Twin then need a persistent volume (`/data`). The settings are the same.

## Backups, going back and uptime check
**`RECOVERY.md` is the one page to open when something is wrong.** In short:

- `sudo bash backup-server.sh install` (once): a backup every night at 03:17 Dubai time, and a check of the three apps every
  5 minutes (a service that fails twice in a row is restarted; see `/var/log/rea-check.log`). Every backup is opened and counted
  before it counts as good.
- `sudo bash set-secret.sh BACKUP` (once): an encrypted copy goes to a second place every night.
- `sudo bash backup-server.sh list | verify NAME | restore SERVICE NAME`: restore saves the present data first and can be undone.
- `sudo bash update-server.sh account spacio`: makes a backup, updates, and goes back by itself when a service does not answer.
- `sudo bash rollback-server.sh`: the version before, by hand.
- `bash tests/recovery_test.sh`: tries all of it on a throwaway server (any computer with Docker, 4 minutes).

## Before real customers
- A test restore of a copy from the second place, on an empty server (`RECOVERY.md`).
- An independent security review.
- Watch the admin list for free-credit abuse.
