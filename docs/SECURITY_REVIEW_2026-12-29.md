# Pre-Release Security Review & IP Protection Report

**Date:** 2026-12-29  
**Scope:** `C:\3EH\rea_spacio`, `C:\3EH\masterplan_twin`, and Oracle Cloud deployment (`platform/deploy/`)

---

## 1. Findings & Fixes Applied Today

| Severity | Finding | Fix Applied |
|---|---|---|
| **HIGH (IP Exposure)** | In hosted mode (`SPACIO_HOSTED=1`), `server.py` gated `/app.html` and `/api/*`, but **unauthenticated visitors could still download raw `/js/*.js` and `/sample/*` files** directly without signing in. | Updated `_hosted_gate()` in `rea_spacio/server.py` to return **HTTP 401** for `/js/*` and `/sample/*` unless the caller has a valid `rea_session` cookie. |
| **HIGH (IP Exposure)** | `spacio.Dockerfile` copied raw, unminified, fully commented `web/js/*.js` source code directly into the production container. | Added a multi-stage `esbuild@0.25.0 --minify` build step in `platform/deploy/spacio.Dockerfile` that strips all comments, whitespace, and shortens local identifiers with **zero source maps** (local dev files remain untouched). |
| **HIGH (Secret Hygiene)** | Hardcoded GitHub PAT (`github_pat_...`) present locally in `platform/deploy/oracle-cloud-init.sh` and `oracle-small-cloud-init.filled.sh`. | Scrubbed the token from `oracle-cloud-init.sh` and added `platform/deploy/*.filled.sh` to `.gitignore`. **Action required:** revoke that PAT on GitHub immediately. |
| **MEDIUM (HTTP Headers)** | `platform/deploy/Caddyfile` only sent `Strict-Transport-Security` and `-Server`. | Added `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`, and `includeSubDomains` on HSTS across all 3 subdomains (`account.`, `spacio.`, `twin.`). |
| **LOW (Source Maps)** | `masterplan_twin/web/vite.config.ts` relied on Vite's implicit default for source maps. | Explicitly set `sourcemap: false` in `web/vite.config.ts`. |

---

## 2. Already Verified Good Controls
- **Network isolation (`docker-compose.small.yml`):** Only `caddy` publishes ports `80` and `443`; `account`, `spacio`, and `twin` run on a private Docker bridge network, and `/internal/*` is blocked with `404` at Caddy.
- **Non-root containers:** Both `spacio.Dockerfile` and `twin.Dockerfile` run as unprivileged UID `10001`, and `data/` / confidential projects are never copied into Docker images.
- **Loopback-only local AI:** The in-app `ai-assistant-panel.js` restricts requests strictly to `127.0.0.1` / `localhost` / `::1`, ensuring zero project data leaves the user’s PC.
- **Optimistic concurrency & input limits:** `rea_spacio/server.py` enforces `base_version`, JSON depth/body caps (`MAX_BODY_HOSTED = 8 MB`), per-user storage quotas (`250 MB`), and rate limits.

---

## 3. Honest Reality on Preventing Reverse Engineering
No website can make client-side browser JavaScript **100% impossible** to reverse-engineer because the browser must download and execute it. However, the layered defense below makes copying your work dramatically harder:

1. **Done today:**
   - Gate `/js/*` and `/sample/*` behind login (`401` for anonymous scrapers).
   - Minify all REA Spacio JS in Docker production builds (`esbuild --minify`, no comments, no source maps).
   - Explicit `sourcemap: false` in Masterplan Twin’s Vite build.
2. **Recommended next (for maximum IP protection before public launch):**
   - **Move proprietary algorithms server-side:** Any high-value custom logic (e.g., Dubai compliance rule tables, Pareto massing optimizer, financial feasibility formulas) that you truly want 100% hidden should run in Python on the server behind authenticated `/api/*` routes so the browser only receives results, never the formulas.
   - **Legal protection:** Publish Terms of Service prohibiting reverse engineering/scraping and add per-account watermarking/audit logging on exports.

---

## 4. Remaining Actions Before Opening Sign-Ups to External Firms
1. **Revoke the exposed GitHub PAT** on GitHub (`Settings → Developer settings → Personal access tokens`) and delete `platform/deploy/oracle-small-cloud-init.filled.sh` once no longer needed.
2. **Move `C:\3EH\rea_spacio\output\ssh-key-2026-12-09.key`** out of the project directory into `C:\Users\RE&DBIM\.ssh\`.
3. **Replace `duckdns.org` with your own custom domain** and configure production OAuth + Paddle live keys + Privacy/Terms/Refund pages.
4. **Install & test nightly backups:** `sudo bash /opt/rea/masterplan_twin/platform/deploy/backup-server.sh install`.
