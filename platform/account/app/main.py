"""REA account service: one sign-in for REA Spacio and Masterplan Twin, credits and the monthly subscription.

Browser flow (all on subdomains of one domain, e.g. account. / spacio. / twin.example.com):
  app sees no session -> /login?next=<app url> -> provider sign-in -> session cookie on the shared parent domain
  -> back to the app. The cookie is HttpOnly, Secure, SameSite=Lax and holds a random token stored here as a hash.
Apps check sessions and spend credits server to server: POST /internal/session and /internal/usage with the
service key. Browsers never see the service key, provider secrets or Paddle keys.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import os
import re
from contextlib import asynccontextmanager
from datetime import timedelta
from html import escape
from pathlib import Path
from typing import Optional
from urllib.parse import quote, urlencode, urlsplit

import httpx
from fastapi import Depends, FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session as DB

from . import billing, pages, providers as prov
from .config import Settings, load_settings
from .db import Identity, Ledger, LoginRequest, User, WebSession, aware, make_engine, make_sessionmaker, now
from .security import RateLimiter, pkce_challenge, random_token, same, sha256_hex
from .service import admin_adjust, audit, create_session, grant_free, lookup_session, revoke_user_sessions, status, subscription_active, upsert_user, use_credit

SESSION_COOKIE, DEVICE_COOKIE, BIND_COOKIE = "rea_session", "rea_device", "rea_login"
APP_RE = re.compile(r"^[a-z]{2,20}$")
ACTION_RE = re.compile(r"^[A-Za-z0-9_.\- ]{1,120}$")
REQUEST_RE = re.compile(r"^[A-Za-z0-9_\-]{8,64}$")
MAX_BODY = 1024 * 1024       # sign-in forms, app calls and Paddle events are all far smaller


class SessionIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class UsageIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    app: str
    action: str
    request_id: str


class UsageByUserIn(BaseModel):
    """A charge the app settles later (deferred or retried) without holding the user's session token."""
    user_id: str = Field(min_length=32, max_length=32)
    app: str
    action: str
    request_id: str


USER_ID_RE = re.compile(r"^[a-f0-9]{32}$")


class AdjustIn(BaseModel):
    delta: int = Field(ge=-100000, le=100000)
    note: str = Field(min_length=3, max_length=300)


class DisableIn(BaseModel):
    disabled: bool


def create_app(settings: Optional[Settings] = None, http: Optional[httpx.AsyncClient] = None) -> FastAPI:
    s = settings or load_settings()
    s.validate()
    engine = make_engine(s.database_url)
    SessionLocal = make_sessionmaker(engine)
    specs = prov.specs(s.microsoft_tenant, include_fake=s.test_fake_oauth)
    limiter = RateLimiter(s.rate_limit_per_min)
    csrf_key = hashlib.sha256(("csrf:" + s.service_key).encode()).digest()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.http = http or httpx.AsyncClient()
        yield
        if http is None:
            await app.state.http.aclose()

    app = FastAPI(title="ArchiTwin Account", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = s

    # ------------------------------------------------------------------ plumbing
    def get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def ip_of(req: Request) -> str:
        if s.trust_proxy and req.headers.get("x-forwarded-for"):
            return req.headers["x-forwarded-for"].split(",")[0].strip()
        return req.client.host if req.client else "?"

    def cookie_kw(max_age: int) -> dict:
        kw = dict(max_age=max_age, httponly=True, secure=s.https, samesite="lax", path="/")
        if s.cookie_domain:
            kw["domain"] = s.cookie_domain
        return kw

    def safe_next(url: Optional[str]) -> str:
        """Only back to this service or to one of the apps: never to another site."""
        default = "/"                                    # the home page with both apps
        if not url:
            return default
        if url.startswith("/") and not url.startswith("//") and "\\" not in url:
            return url
        try:
            u = urlsplit(url)
        except ValueError:
            return default
        return url if f"{u.scheme}://{u.netloc}" in s.trusted_origins else default

    def csrf_for(token: str) -> str:
        return hmac.new(csrf_key, token.encode(), hashlib.sha256).hexdigest()

    def same_origin_post(req: Request) -> None:
        origin = req.headers.get("origin")
        if origin and origin not in s.trusted_origins:
            raise HTTPException(403, "Cross-site request refused.")
        if req.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "Cross-site request refused.")

    def public_host(internal: str) -> dict:
        """The Host header of the app at this internal address (http://spacio:8080 -> spacio.example.com).
        REA Spacio answers only to its public name, so without it the deletion of cloud projects is refused."""
        name = (urlsplit(internal).hostname or "").split(".")[0]
        return next(({"Host": urlsplit(o).netloc} for o in s.app_origins if (urlsplit(o).hostname or "").split(".")[0] == name), {})

    def apps_list() -> list[tuple[str, str]]:
        names = {"spacio": "ArchiTwin Concept", "twin": "ArchiTwin Hub"}
        out = []
        for o in s.app_origins:
            host = urlsplit(o).hostname or ""
            label = next((v for k, v in names.items() if host.startswith(k)), host)
            out.append((label, o + "/"))
        return out

    @app.middleware("http")
    async def guard(req: Request, call_next):
        size = req.headers.get("content-length") or "0"
        if not size.isdigit() or int(size) > MAX_BODY:
            return JSONResponse({"detail": "Request is too large."}, status_code=413, headers={"Connection": "close"})
        if len(req.headers.get("range") or "") > 100:
            return JSONResponse({"detail": "Bad range."}, status_code=416)
        if not req.url.path.startswith(("/internal/", "/media/", "/downloads/")) and not limiter.allow(f"{ip_of(req)}:{req.url.path.split('/')[1]}"):
            return JSONResponse({"detail": "Too many requests. Try again in a minute."}, status_code=429)
        resp = await call_next(req)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        cacheable = (req.url.path.startswith("/media/") or (req.url.path.startswith("/downloads/") and req.url.path.endswith(".exe"))) and resp.status_code in (200, 206)
        resp.headers["Cache-Control"] = "public, max-age=3600" if cacheable else "no-store"
        nonce = getattr(req.state, "csp_nonce", None)
        if nonce:   # the Paddle checkout page: Paddle.js and its payment frame, nothing else from outside
            resp.headers["Content-Security-Policy"] = (
                f"default-src 'none'; script-src 'nonce-{nonce}' https://cdn.paddle.com; "
                "style-src 'unsafe-inline' https://cdn.paddle.com; img-src 'self' data: https://*.paddle.com; "
                "frame-src https://buy.paddle.com https://sandbox-buy.paddle.com; "
                "connect-src https://*.paddle.com; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        else:
            resp.headers["Content-Security-Policy"] = ("default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; media-src 'self'; "
                                                       "form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        if s.https:
            resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return resp

    def signed_in(req: Request, db: DB) -> Optional[tuple[WebSession, User]]:
        return lookup_session(db, s, req.cookies.get(SESSION_COOKIE))

    def require_service(x_service_key: str = Header(default="")) -> None:
        if not x_service_key or not same(x_service_key, s.service_key):
            raise HTTPException(401, "Bad service key.")

    def to_login(next_url: str) -> RedirectResponse:
        return RedirectResponse(f"/login?next={quote(next_url, safe='')}", 303)

    # ------------------------------------------------------------------ sign-in
    @app.get("/login", response_class=HTMLResponse)
    def login_page(request: Request, next: str = "", db: DB = Depends(get_db)):
        dest = safe_next(next)
        if signed_in(request, db):
            return RedirectResponse(dest, 303)
        bind = random_token(24)
        rid = random_token(32)
        db.add(LoginRequest(id=rid, next_url=dest, binding_hash=sha256_hex(bind), expires_at=now() + timedelta(minutes=10)))
        db.commit()
        avail = [(n, specs[n].label) for n in specs if n in s.providers]
        resp = HTMLResponse(pages.choose(s.product_name, rid, avail, s.free_credits))
        resp.set_cookie(BIND_COOKIE, bind, max_age=600, httponly=True, secure=s.https, samesite="lax", path="/auth")
        return resp

    def bound(request: Request, lr: LoginRequest) -> bool:
        b = request.cookies.get(BIND_COOKIE)
        return bool(b) and same(sha256_hex(b), lr.binding_hash)

    @app.get("/auth/login/{provider}")
    def provider_start(provider: str, request: Request, req: str = "", db: DB = Depends(get_db)):
        lr = db.get(LoginRequest, req) if req else None
        if provider not in s.providers or not lr or lr.used or aware(lr.expires_at) <= now() or not bound(request, lr):
            return HTMLResponse(pages.message("Sign-in expired", "Please start again.", ("Sign in", "/login")), status_code=400)
        state, verifier = random_token(32), random_token(48)
        lr.provider, lr.oauth_state_hash, lr.provider_verifier = provider, sha256_hex(state), verifier
        db.commit()
        return RedirectResponse(prov.authorize_url(specs[provider], s.providers[provider].client_id, f"{s.base_url}/auth/callback/{provider}",
                                                   state, pkce_challenge(verifier)), 302)

    if s.test_fake_oauth:
        @app.get("/auth/test-fake/authorize")
        def test_fake_authorize(state: str = "", redirect_uri: str = ""):
            expected = f"{s.base_url}/auth/callback/fake"
            if redirect_uri != expected or not state:
                raise HTTPException(400, "Bad fake authorize request.")
            return RedirectResponse(f"{expected}?{urlencode({'state': state, 'code': 'fake-ok'})}", 302)

    @app.get("/auth/callback/{provider}")
    async def provider_callback(provider: str, request: Request, state: str = "", code: str = "", error: str = "", db: DB = Depends(get_db)):
        lr = db.scalar(select(LoginRequest).where(LoginRequest.oauth_state_hash == sha256_hex(state))) if state else None
        if not lr or lr.provider != provider or lr.used or aware(lr.expires_at) <= now() or not bound(request, lr):
            return HTMLResponse(pages.message("Sign-in expired", "Please start again.", ("Sign in", "/login")), status_code=400)
        lr.used, lr.oauth_state_hash = True, None
        if error or not code:
            db.commit()
            return HTMLResponse(pages.message("Sign-in cancelled", "Nothing was changed.", ("Try again", "/login")), status_code=400)
        spec, cfg = specs[provider], s.providers[provider]
        try:
            if provider == "fake" and s.test_fake_oauth:
                if code != "fake-ok":
                    raise prov.ProviderError("Bad fake code.")
                p = prov.Profile(
                    provider="fake",
                    subject=os.environ.get("ACCOUNT_TEST_FAKE_SUB", "fake-user-1"),
                    email=os.environ.get("ACCOUNT_TEST_FAKE_EMAIL", "test@rea.test"),
                    email_verified=True,
                    name=os.environ.get("ACCOUNT_TEST_FAKE_NAME", "Test Architect"),
                )
            else:
                at = await prov.exchange(request.app.state.http, spec, cfg.client_id, cfg.client_secret, code, f"{s.base_url}/auth/callback/{provider}", lr.provider_verifier)
                p = await prov.profile(request.app.state.http, spec, at)
        except (prov.ProviderError, httpx.HTTPError, KeyError, ValueError):
            db.commit()
            return HTMLResponse(pages.message("Sign-in failed", f"{spec.label} did not confirm the sign-in.", ("Try again", "/login")), status_code=502)
        user = upsert_user(db, p, ip_of(request))
        if user.disabled:
            db.commit()
            return HTMLResponse(pages.message("Account disabled", "Contact support."), status_code=403)
        device = request.cookies.get(DEVICE_COOKIE)
        if not device or not re.fullmatch(r"[A-Za-z0-9_\-]{20,64}", device):
            device = random_token(24)
        added = grant_free(db, s, user, device)
        token = create_session(db, s, user, device, request.headers.get("user-agent"))
        audit(db, "web_session", user.id, ip_of(request), free_added=added)
        db.commit()
        resp = RedirectResponse(lr.next_url, 303)
        resp.set_cookie(SESSION_COOKIE, token, **cookie_kw(s.session_days * 86400))
        resp.set_cookie(DEVICE_COOKIE, device, max_age=2 * 365 * 86400, httponly=True, secure=s.https, samesite="lax", path="/")
        resp.delete_cookie(BIND_COOKIE, path="/auth")
        return resp

    @app.post("/logout")
    def logout(request: Request, csrf: str = Form(""), db: DB = Depends(get_db)):
        same_origin_post(request)
        token = request.cookies.get(SESSION_COOKIE) or ""
        found = lookup_session(db, s, token, touch=False)
        if found:
            if not same(csrf, csrf_for(token)):
                raise HTTPException(403, "Please use the Sign out button.")
            sess, user = found
            sess.revoked_at = now()
            audit(db, "sign_out", user.id)
            db.commit()
        resp = HTMLResponse(pages.message("Signed out", "You are signed out of ArchiTwin Concept and ArchiTwin Hub.", ("Sign in again", "/login"), product=s.product_name))
        resp.delete_cookie(SESSION_COOKIE, path="/", domain=s.cookie_domain)
        return resp

    # ------------------------------------------------------------------ account page
    @app.get("/", response_class=HTMLResponse)
    def account_page(request: Request, db: DB = Depends(get_db)):
        found = signed_in(request, db)
        if not found:
            return HTMLResponse(pages.landing(s.product_name, s.free_credits, s))   # public front page; no account data
        _, user = found
        return pages.account(s.product_name, status(user, s), csrf_for(request.cookies[SESSION_COOKIE]), bool(s.paddle_api_key and s.paddle_price_id), apps_list(),
                             plans=_plan_labels())

    @app.post("/account/delete")
    async def delete_account(request: Request, csrf: str = Form(""), db: DB = Depends(get_db)):
        same_origin_post(request)
        token = request.cookies.get(SESSION_COOKIE) or ""
        found = lookup_session(db, s, token, touch=False)
        if not found or not same(csrf, csrf_for(token)):
            raise HTTPException(403, "Please sign in again.")
        _, user = found
        if user.sub_status in ("active", "trialing"):
            return HTMLResponse(pages.message("Cancel the subscription first", "Open Manage subscription, cancel, then delete the account.", ("Back", "/")), status_code=409)
        db.query(Identity).filter(Identity.user_id == user.id).delete()
        revoke_user_sessions(db, user.id)
        user.email, user.name, user.disabled = None, None, True
        # each app deletes this person's cloud projects
        failed = []
        for base in s.app_internal_urls:
            try:
                r = await request.app.state.http.post(f"{base}/internal/delete-user", json={"user_id": user.id},
                                                      headers={"X-Service-Key": s.service_key, **public_host(base)}, timeout=20)
                if r.status_code != 200:
                    failed.append(base)
            except httpx.HTTPError:
                failed.append(base)
        audit(db, "account_deleted", user.id, apps_failed=failed)
        db.commit()
        resp = HTMLResponse(pages.message("Account deleted", "Your sign-in details and your cloud projects were removed." if not failed else
                                          "Your sign-in details were removed, but some cloud projects could not be deleted just now. Contact us and we will remove them.",
                                          ("Contact", "/contact") if failed else ("Front page", "/")))
        resp.delete_cookie(SESSION_COOKIE, path="/", domain=s.cookie_domain)
        return resp

    @app.get("/api/me")
    def api_me(request: Request, db: DB = Depends(get_db)):
        found = signed_in(request, db)
        if not found:
            raise HTTPException(401, "Not signed in.")
        return status(found[1], s)

    @app.get("/api/ledger")
    def api_ledger(request: Request, db: DB = Depends(get_db), limit: int = 50):
        found = signed_in(request, db)
        if not found:
            raise HTTPException(401, "Not signed in.")
        rows = db.scalars(select(Ledger).where(Ledger.user_id == found[1].id).order_by(Ledger.id.desc()).limit(min(max(limit, 1), 200)))
        return [{"at": aware(r.created_at).isoformat(), "delta": r.delta, "balance": r.balance_after, "reason": r.reason, "app": r.app, "action": r.action} for r in rows]

    # ------------------------------------------------------------------ billing
    def _plan_labels() -> dict:
        cur = s.plan_currency or ""
        out = {"monthly": f"{s.plan_price} {cur}".strip()} if s.plan_price else {}
        if s.yearly_offered:
            out["yearly"] = f"{s.plan_price_yearly} {cur}".strip()
        return out

    @app.get("/billing/subscribe")
    async def subscribe(request: Request, plan: str = "monthly", db: DB = Depends(get_db)):
        plan = plan if plan in billing.PLANS else "monthly"
        found = signed_in(request, db)
        if not found:
            return to_login("/billing/subscribe" + ("?plan=yearly" if plan == "yearly" else ""))
        _, user = found
        if user.sub_status in ("active", "trialing"):
            return RedirectResponse("/", 303)
        try:
            url = await billing.checkout_url(request.app.state.http, s, db, user, plan)
        except billing.BillingError as e:
            return HTMLResponse(pages.message("Payments not available", f"{e} Nothing was charged. Contact us and we will help you subscribe.", ("Contact", "/contact")), status_code=503)
        audit(db, "checkout_started", user.id, plan=plan)
        db.commit()
        return RedirectResponse(url, 303)

    @app.get("/billing/portal")
    async def portal(request: Request, db: DB = Depends(get_db)):
        found = signed_in(request, db)
        if not found:
            return to_login("/billing/portal")
        try:
            return RedirectResponse(await billing.portal_url(request.app.state.http, s, found[1]), 303)
        except billing.BillingError as e:
            return HTMLResponse(pages.message("Nothing to manage yet", str(e), ("Back", "/")), status_code=409)

    @app.get("/billing/checkout", response_class=HTMLResponse)
    def billing_checkout(request: Request):
        """Paddle's "default payment link": Paddle sends the buyer here with ?_ptxn=txn_..., and Paddle.js opens the
        payment form for that transaction. Paddle handles the card; nothing about it reaches this server."""
        if not s.paddle_client_token:
            return HTMLResponse(pages.message("Payments not available", "Payments are not set up on this server yet.", ("Back", "/")), status_code=503)
        nonce = secrets.token_urlsafe(16)
        request.state.csp_nonce = nonce
        return pages.checkout_page(s.product_name, s.paddle_client_token, s.paddle_env, f"{s.base_url}/billing/done", nonce)

    @app.get("/billing/done", response_class=HTMLResponse)
    def billing_done():
        return pages.message("Thank you", "Your subscription is being set up; it is usually active within a minute.", ("Back to your apps", "/"))

    @app.post("/webhooks/paddle")
    async def paddle_webhook(request: Request, db: DB = Depends(get_db)):
        raw = b""
        async for part in request.stream():       # nothing large is held before the signature is checked
            raw += part
            if len(raw) > MAX_BODY:
                raise HTTPException(413, "Request is too large.")
        if not billing.verify_signature(request.headers.get("paddle-signature"), raw, s.paddle_webhook_secret or "", s.paddle_tolerance_s):
            raise HTTPException(401, "Bad signature.")
        try:
            event = billing.parse(raw)
        except ValueError:
            raise HTTPException(400, "Bad JSON.")
        result = billing.handle_event(db, event)
        db.commit()
        return {"ok": True, "result": result}

    # ------------------------------------------------------------------ for the apps (server to server)
    @app.post("/internal/session", dependencies=[Depends(require_service)])
    def internal_session(body: SessionIn, db: DB = Depends(get_db)):
        found = lookup_session(db, s, body.token)
        if not found:
            raise HTTPException(401, "Not signed in.")
        return status(found[1], s)

    @app.post("/internal/usage", dependencies=[Depends(require_service)])
    def internal_usage(body: UsageIn, db: DB = Depends(get_db)):
        if not APP_RE.match(body.app) or not ACTION_RE.match(body.action) or not REQUEST_RE.match(body.request_id):
            raise HTTPException(400, "Bad app, action or request id.")
        found = lookup_session(db, s, body.token)
        if not found:
            raise HTTPException(401, "Not signed in.")
        _, user = found
        r = use_credit(db, user, body.app, body.action, body.request_id)
        db.commit()
        out = {**r, **status(user, s)}
        if not r["allowed"]:
            out["message"] = f"Your {s.free_credits} free credits are used up. Subscribe to keep using ArchiTwin Concept and ArchiTwin Hub."
            out["subscribe_url"] = f"{s.base_url}/pricing"          # shows the price and both periods before Paddle opens
            return JSONResponse(out, status_code=402)
        return out

    @app.post("/internal/usage-by-user", dependencies=[Depends(require_service)])
    def internal_usage_by_user(body: UsageByUserIn, db: DB = Depends(get_db)):
        """Settle a charge for work that already succeeded, by account id (service key only).
        The same request_id is never charged twice; disabled or deleted accounts are refused."""
        if (not USER_ID_RE.match(body.user_id) or not APP_RE.match(body.app) or not ACTION_RE.match(body.action)
                or not REQUEST_RE.match(body.request_id)):
            raise HTTPException(400, "Bad user, app, action or request id.")
        user = db.get(User, body.user_id)
        if not user or user.disabled:
            raise HTTPException(404, "No such account.")
        r = use_credit(db, user, body.app, body.action, body.request_id)
        db.commit()
        out = {**r, **status(user, s)}
        if not r["allowed"]:
            return JSONResponse(out, status_code=402)
        return out

    # ------------------------------------------------------------------ admin
    def admin_user(request: Request, db: DB = Depends(get_db)) -> User:
        found = signed_in(request, db)
        if not found or not found[1].email or found[1].email not in s.admin_emails:
            raise HTTPException(403, "Admins only.")
        return found[1]

    @app.get("/admin/users")
    def admin_users(q: str = "", limit: int = 50, _: User = Depends(admin_user), db: DB = Depends(get_db)):
        stmt = select(User).order_by(User.created_at.desc()).limit(min(max(limit, 1), 500))
        if q:
            like = f"%{q.lower()}%"
            stmt = stmt.where(or_(func.lower(User.email).like(like), func.lower(User.name).like(like), User.id == q))
        return [{"id": u.id, "email": u.email, "name": u.name, "credits": u.credits, "subscription": u.sub_status,
                 "created": aware(u.created_at).isoformat(), "disabled": u.disabled} for u in db.scalars(stmt)]

    @app.post("/admin/users/{user_id}/credits")
    def admin_credits(user_id: str, body: AdjustIn, request: Request, by: User = Depends(admin_user), db: DB = Depends(get_db)):
        same_origin_post(request)
        user = db.get(User, user_id)
        if not user:
            raise HTTPException(404, "No such user.")
        left = admin_adjust(db, user, body.delta, body.note, by.email)
        db.commit()
        return {"credits": left}

    @app.post("/admin/users/{user_id}/disabled")
    def admin_disable(user_id: str, body: DisableIn, request: Request, by: User = Depends(admin_user), db: DB = Depends(get_db)):
        same_origin_post(request)
        user = db.get(User, user_id)
        if not user:
            raise HTTPException(404, "No such user.")
        user.disabled = body.disabled
        if body.disabled:
            revoke_user_sessions(db, user.id)
        audit(db, "admin_disable", user.id, by=by.email, disabled=body.disabled)
        db.commit()
        return {"disabled": user.disabled}

    # ------------------------------------------------------------------ the front page's intro video (fixed list, no paths from the request)
    MEDIA_DIR = Path(__file__).parent / "static"
    MEDIA = {"intro.mp4": "video/mp4", "intro-poster.jpg": "image/jpeg", "site/icon.svg": "image/svg+xml", "site/og.jpg": "image/jpeg",
             "site/sample-report.pdf": "application/pdf",       # made by REA Spacio from its sample project (tests/browser/capture_pictures.js)
             **{f"site/{n}.webp": "image/webp" for n in ("money", "money-phone", "client-phone", "floor-plan", *(f"report-{i}" for i in range(1, 7)))}}

    @app.get("/media/{name}")
    def media(name: str):
        key = name if name in MEDIA else f"site/{name}"
        if key not in MEDIA:
            raise HTTPException(404, "Not found.")
        return FileResponse(MEDIA_DIR / key, media_type=MEDIA[key])

    # ------------------------------------------------------------------ search engines
    # /login is not blocked here: it carries "noindex", which a crawler must be able to read.
    @app.get("/robots.txt", response_class=PlainTextResponse)
    def robots():
        return "User-agent: *\n" + "".join(f"Disallow: {p}\n" for p in ("/admin/", "/api/", "/auth/", "/billing/", "/internal/")) + f"\nSitemap: {s.base_url}/sitemap.xml\n"

    @app.get("/sitemap.xml")
    def sitemap():
        urls = "".join(f"<url><loc>{escape(s.base_url + p)}</loc></url>" for p in ("/", "/pricing", "/sample-report", "/revit", "/contact", "/terms", "/privacy", "/refund-policy"))
        return Response(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>', media_type="application/xml")

    # ------------------------------------------------------------------ REA for Revit: installer and update list
    # REA_REVIT_DOWNLOADS lets tests use a temporary folder (never the real installer files)
    REVIT_DIR = Path(os.environ.get("REA_REVIT_DOWNLOADS") or MEDIA_DIR / "downloads" / "rea-revit")
    REVIT_NAME = re.compile(r"^(REA-for-Revit-Setup(-\d{1,4}\.\d{1,4}\.\d{1,5})?\.exe|latest\.json)$")

    @app.get("/downloads/rea-revit/{name}")
    def rea_revit_download(name: str):
        """The installer (stable name and versioned names, used by automatic updates) and latest.json."""
        path = REVIT_DIR / name
        if not REVIT_NAME.match(name) or not path.is_file():
            raise HTTPException(404, "Not found.")
        if name == "latest.json":
            resp = FileResponse(path, media_type="application/json")
            resp.headers["Access-Control-Allow-Origin"] = "*"       # public version info, read by REA Spacio
            return resp
        return FileResponse(path, media_type="application/vnd.microsoft.portable-executable", filename=name)

    @app.get("/revit", response_class=HTMLResponse)
    def revit_view():
        version = None
        try:
            import json as _json
            version = _json.loads((REVIT_DIR / "latest.json").read_text())["version"]
        except Exception:
            pass
        return HTMLResponse(pages.revit_page(s.product_name, version))

    # ------------------------------------------------------------------ public legal, pricing & contact pages
    @app.get("/pricing", response_class=HTMLResponse)
    def pricing_view(request: Request, db: DB = Depends(get_db)):
        found = signed_in(request, db)
        return pages.pricing_page(s, status(found[1], s) if found else None)

    @app.get("/subscribe")
    def subscribe_short():
        """The address REA Spacio opens when it sees, before a render, that the credits are used up."""
        return RedirectResponse("/pricing", 303)

    @app.get("/sample-report", response_class=HTMLResponse)
    def sample_report_view():
        return pages.sample_report_page(s)

    @app.get("/terms", response_class=HTMLResponse)
    def terms_view():
        return pages.terms_page(s)

    @app.get("/refund-policy", response_class=HTMLResponse)
    def refund_view():
        return pages.refund_page(s)

    @app.get("/privacy", response_class=HTMLResponse)
    def privacy_view():
        return pages.privacy_page(s)

    @app.get("/contact", response_class=HTMLResponse)
    def contact_view():
        return pages.contact_page(s)

    @app.get("/healthz")
    def health():
        return {"ok": True, "legal_pages_complete": s.legal_pages_complete}

    return app
