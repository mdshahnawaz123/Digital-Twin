"""Settings from environment variables only. Secrets never live in code or in the browser."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urlsplit


def _env(name: str, default: Optional[str] = None) -> Optional[str]:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


def _int(name: str, default: int) -> int:
    v = _env(name)
    return int(v) if v is not None else default


@dataclass
class Provider:
    client_id: str
    client_secret: str


@dataclass
class Settings:
    base_url: str = "http://127.0.0.1:8080"              # this service, e.g. https://account.example.com
    app_origins: tuple = ()                               # the apps, e.g. https://spacio.example.com, https://twin.example.com
    cookie_domain: Optional[str] = None                   # e.g. .example.com (shared by the subdomains)
    database_url: str = "sqlite:///./account.db"
    service_key: str = ""                                 # the apps' key for /internal (server to server only)
    session_days: int = 30
    session_max_days: int = 90
    free_credits: int = 500
    max_free_per_device: int = 2
    admin_emails: frozenset = frozenset()
    microsoft_tenant: str = "common"
    providers: dict = field(default_factory=dict)
    paddle_env: str = "sandbox"
    paddle_api_key: Optional[str] = None
    paddle_webhook_secret: Optional[str] = None
    paddle_price_id: Optional[str] = None
    paddle_tolerance_s: int = 60
    rate_limit_per_min: int = 120
    trust_proxy: bool = False
    product_name: str = "REA"
    app_internal_urls: tuple = ()                        # apps' internal addresses, told when an account is deleted

    @property
    def paddle_api_base(self) -> str:
        return "https://api.paddle.com" if self.paddle_env == "live" else "https://sandbox-api.paddle.com"

    @property
    def https(self) -> bool:
        return self.base_url.startswith("https://")

    @property
    def origin(self) -> str:
        u = urlsplit(self.base_url)
        return f"{u.scheme}://{u.netloc}"

    @property
    def trusted_origins(self) -> set:
        return {self.origin, *self.app_origins}

    def validate(self) -> None:
        if len(self.service_key) < 32:
            raise RuntimeError("SERVICE_KEY must be a random value of at least 32 characters.")
        if self.paddle_env not in ("sandbox", "live"):
            raise RuntimeError("PADDLE_ENV must be 'sandbox' or 'live'.")
        if self.paddle_env == "live" and not self.https:
            raise RuntimeError("Live payments need BASE_URL on https.")
        for o in self.app_origins:
            if not (o.startswith("https://") or o.startswith("http://127.0.0.1") or o.startswith("http://localhost")):
                raise RuntimeError(f"APP_ORIGINS must be https (got {o}).")


PROVIDER_NAMES = ("google", "microsoft", "facebook", "github")


def load_settings() -> Settings:
    providers = {}
    for p in PROVIDER_NAMES:
        cid, sec = _env(f"{p.upper()}_CLIENT_ID"), _env(f"{p.upper()}_CLIENT_SECRET")
        if cid and sec:
            providers[p] = Provider(cid, sec)
    s = Settings(
        base_url=(_env("BASE_URL", "http://127.0.0.1:8080") or "").rstrip("/"),
        app_origins=tuple(o.strip().rstrip("/") for o in (_env("APP_ORIGINS", "") or "").split(",") if o.strip()),
        cookie_domain=_env("COOKIE_DOMAIN"),
        database_url=_env("DATABASE_URL", "sqlite:///./account.db"),
        service_key=_env("SERVICE_KEY", "") or "",
        session_days=_int("SESSION_DAYS", 30),
        session_max_days=_int("SESSION_MAX_DAYS", 90),
        free_credits=_int("FREE_CREDITS", 500),
        max_free_per_device=_int("MAX_FREE_ACCOUNTS_PER_DEVICE", 2),
        admin_emails=frozenset(e.strip().lower() for e in (_env("ADMIN_EMAILS", "") or "").split(",") if e.strip()),
        microsoft_tenant=_env("MICROSOFT_TENANT", "common"),
        providers=providers,
        paddle_env=_env("PADDLE_ENV", "sandbox"),
        paddle_api_key=_env("PADDLE_API_KEY"),
        paddle_webhook_secret=_env("PADDLE_WEBHOOK_SECRET"),
        paddle_price_id=_env("PADDLE_PRICE_ID"),
        paddle_tolerance_s=_int("PADDLE_SIGNATURE_TOLERANCE_SECONDS", 60),
        rate_limit_per_min=_int("RATE_LIMIT_PER_MINUTE", 120),
        trust_proxy=(_env("TRUST_PROXY", "false") or "").lower() in ("1", "true", "yes"),
        product_name=_env("PRODUCT_NAME", "REA"),
        app_internal_urls=tuple(o.strip().rstrip("/") for o in (_env("APP_INTERNAL_URLS", "") or "").split(",") if o.strip()),
    )
    s.validate()
    return s
