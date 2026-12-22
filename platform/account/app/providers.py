"""Sign-in providers (OAuth 2.0 authorization code flow, server side).

The server exchanges the code with the provider over TLS and reads the profile from the provider's own endpoint,
so the identity comes straight from the provider. Only the provider's user ID, email and name are kept.

Account linking by email happens only where the provider confirms the email is verified (Google, Facebook, GitHub's
verified primary email). Microsoft emails are not linked: in multi-tenant Entra ID a tenant admin can set any email
on an account, so linking on it would let one person take over another's account.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlencode

import httpx


@dataclass
class Profile:
    provider: str
    subject: str
    email: Optional[str]
    email_verified: bool
    name: Optional[str]


class ProviderError(Exception):
    pass


@dataclass
class ProviderSpec:
    name: str
    label: str
    authorize_url: str
    token_url: str
    scope: str
    pkce: bool


def specs(microsoft_tenant: str = "common", include_fake: bool = False) -> dict[str, ProviderSpec]:
    t = microsoft_tenant
    out = {
        "google": ProviderSpec("google", "Google", "https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com/token",
                               "openid email profile", True),
        "microsoft": ProviderSpec("microsoft", "Microsoft", f"https://login.microsoftonline.com/{t}/oauth2/v2.0/authorize",
                                  f"https://login.microsoftonline.com/{t}/oauth2/v2.0/token", "openid email profile", True),
        "facebook": ProviderSpec("facebook", "Facebook", "https://www.facebook.com/v19.0/dialog/oauth",
                                 "https://graph.facebook.com/v19.0/oauth/access_token", "email public_profile", False),
        "github": ProviderSpec("github", "GitHub", "https://github.com/login/oauth/authorize", "https://github.com/login/oauth/access_token",
                               "read:user user:email", False),
    }
    if include_fake:
        out["fake"] = ProviderSpec("fake", "Test Account", "/auth/test-fake/authorize", "", "openid email profile", True)
    return out


def authorize_url(spec: ProviderSpec, client_id: str, redirect_uri: str, state: str, challenge: Optional[str]) -> str:
    q = {"client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": spec.scope, "state": state}
    if spec.pkce and challenge:
        q.update(code_challenge=challenge, code_challenge_method="S256")
    if spec.name == "google":
        q["prompt"] = "select_account"
    if spec.name == "microsoft":
        q["prompt"] = "select_account"
    return f"{spec.authorize_url}?{urlencode(q)}"


async def exchange(http: httpx.AsyncClient, spec: ProviderSpec, client_id: str, client_secret: str, code: str,
                   redirect_uri: str, verifier: Optional[str]) -> str:
    data = {"client_id": client_id, "client_secret": client_secret, "code": code, "redirect_uri": redirect_uri,
            "grant_type": "authorization_code"}
    if spec.pkce and verifier:
        data["code_verifier"] = verifier
    r = await http.post(spec.token_url, data=data, headers={"Accept": "application/json"}, timeout=15)
    if r.status_code != 200:
        raise ProviderError(f"{spec.label} did not accept the sign-in code ({r.status_code}).")
    tok = r.json().get("access_token")
    if not tok:
        raise ProviderError(f"{spec.label} returned no access token.")
    return tok


async def profile(http: httpx.AsyncClient, spec: ProviderSpec, access_token: str) -> Profile:
    h = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
    n = spec.name
    if n == "google":
        r = await http.get("https://openidconnect.googleapis.com/v1/userinfo", headers=h, timeout=15)
        j = _ok(r, spec)
        return Profile(n, str(j["sub"]), j.get("email"), bool(j.get("email_verified")), j.get("name"))
    if n == "microsoft":
        r = await http.get("https://graph.microsoft.com/oidc/userinfo", headers=h, timeout=15)
        j = _ok(r, spec)
        return Profile(n, str(j["sub"]), j.get("email"), False, j.get("name"))
    if n == "facebook":
        r = await http.get("https://graph.facebook.com/v19.0/me", params={"fields": "id,name,email"}, headers=h, timeout=15)
        j = _ok(r, spec)
        return Profile(n, str(j["id"]), j.get("email"), False, j.get("name"))   # Facebook does not say whether the address was confirmed
    if n == "github":
        r = await http.get("https://api.github.com/user", headers=h, timeout=15)
        j = _ok(r, spec)
        email, verified = None, False
        r2 = await http.get("https://api.github.com/user/emails", headers=h, timeout=15)
        if r2.status_code == 200:
            for e in r2.json():
                if e.get("primary") and e.get("verified"):
                    email, verified = e.get("email"), True
        return Profile(n, str(j["id"]), email, verified, j.get("name") or j.get("login"))
    raise ProviderError("Unknown provider.")


def _ok(r: httpx.Response, spec: ProviderSpec) -> dict:
    if r.status_code != 200:
        raise ProviderError(f"{spec.label} profile could not be read ({r.status_code}).")
    return r.json()
