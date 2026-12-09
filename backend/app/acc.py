"""ACC connector (Project ▾ → ☁ ACC), kept apart from the normal upload / BOQ / schedules code.

A *link set* pairs files in Autodesk Construction Cloud:
  * geometry: one or more .ifc files, downloaded to this computer and processed like an upload (3D, quantities);
  * parameters: one .nwd / .nwc file, whose properties are read from the viewer translation ACC already made
    (Model Derivative "properties"; no new translation job is started).
Each NWD object is linked to an IFC element by GlobalId, in this order:
  1. a 22-character IFC GlobalId found in the object's properties (IfcGUID, GlobalId, ...);
  2. a GUID (36 characters) compressed to IFC form, e.g. Navisworks Item ▸ GUID;
  3. a Revit UniqueId converted to the IFC GlobalId Revit exports (episode GUID XOR element id);
  4. Revit Element ID = IFC Tag (Revit writes the element id to Tag), within the IFC whose name matches the
     object's source file when the link set has several IFCs.

Security: the APS client secret and the users' Autodesk tokens stay in data/acc on this computer (never returned by
the API, never logged); NWD properties are cached in data/acc/props. Nothing here talks to any AI provider.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote, urlencode

import httpx

from app.config import settings

log = logging.getLogger("masterplan.acc")

APS = "https://developer.api.autodesk.com"
SCOPES = "data:read viewables:read"
GEOMETRY_EXT = (".ifc",)
PARAM_EXT = (".nwd", ".nwc")
DEFAULT_CALLBACK = "http://localhost:8810/api/acc/callback"


class AccError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------------------------------------------------------- files
def acc_dir() -> Path:
    d = settings.data_dir / "acc"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read(p: Path, default: Any = None) -> Any:
    try:
        return json.loads(p.read_text("utf-8"))
    except (OSError, ValueError):
        return default


def _write(p: Path, value: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(value), "utf-8")
    tmp.replace(p)


# ----------------------------------------------------------------------------------------------------- APS app settings
# Two places, the .env file wins for each value it fills in:
#   <repo>/.env (or MT_ACC_ENV_FILE): APS_CLIENT_ID, APS_CLIENT_SECRET, APS_CALLBACK_URL, APS_ACCESS (app | user)
#   data/acc/aps_app.json: what an admin saved in the ACC panel
# APS_ACCESS=app (default): the APS app's own access (2-legged; works when the app is a Custom Integration in ACC).
# APS_ACCESS=user: each editor signs in with Autodesk (3-legged; the APS app must be a Traditional Web App with the
# callback URL registered).
ENV_KEYS = {"APS_CLIENT_ID": "client_id", "APS_CLIENT_SECRET": "client_secret", "APS_CALLBACK_URL": "callback_url", "APS_ACCESS": "access"}


def env_file() -> Path:
    from app.config import get_repo_root
    raw = os.environ.get("MT_ACC_ENV_FILE")
    return Path(raw) if raw else get_repo_root() / ".env"


def env_settings() -> Dict[str, str]:
    out: Dict[str, str] = {}
    try:
        lines = env_file().read_text("utf-8-sig").splitlines()
    except OSError:
        lines = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k in ENV_KEYS and v:
            out[ENV_KEYS[k]] = v
    for k, name in ENV_KEYS.items():  # real environment variables win over the file
        if os.environ.get(k, "").strip():
            out[name] = os.environ[k].strip()
    return out


def app_settings() -> Dict[str, Any]:
    s = dict(_read(acc_dir() / "aps_app.json", {}) or {})
    s.update(env_settings())
    if s.get("access") not in ("app", "user"):
        s["access"] = "app"
    return s


def public_app_settings() -> Dict[str, Any]:
    s = app_settings()
    return {"client_id": s.get("client_id", ""), "secret_set": bool(s.get("client_secret")),
            "callback_url": s.get("callback_url") or DEFAULT_CALLBACK, "access": s["access"],
            "from_env": sorted(env_settings().keys() - {"client_secret"}) + (["client_secret"] if "client_secret" in env_settings() else []),
            "env_file": str(env_file())}


def save_app_settings(client_id: str, client_secret: Optional[str], callback_url: Optional[str], access: Optional[str] = None) -> Dict[str, Any]:
    client_id = (client_id or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9]{16,64}", client_id):
        raise AccError("The Client ID is the 32 to 48 letters and numbers shown on your APS app page")
    cb = (callback_url or DEFAULT_CALLBACK).strip()
    if not re.fullmatch(r"http://(localhost|127\.0\.0\.1)(:\d+)?/api/acc/callback", cb):
        raise AccError("The callback URL must be on this computer, e.g. " + DEFAULT_CALLBACK)
    if access is not None and access not in ("app", "user"):
        raise AccError("Access must be 'app' or 'user'")
    cur = _read(acc_dir() / "aps_app.json", {}) or {}
    s = {"client_id": client_id, "callback_url": cb, "client_secret": cur.get("client_secret", ""), "access": access or cur.get("access", "app")}
    if client_secret is not None and client_secret.strip():
        sec = client_secret.strip()
        if not re.fullmatch(r"[A-Za-z0-9_\-+/=.]{16,128}", sec):
            raise AccError("That does not look like an APS client secret")
        s["client_secret"] = sec
    if cur.get("client_id") and cur.get("client_id") != client_id:
        for f in (acc_dir() / "tokens").glob("*.json"):  # tokens of another app are useless
            f.unlink(missing_ok=True)
    _write(acc_dir() / "aps_app.json", s)
    _app_token.clear()
    return public_app_settings()


def is_configured() -> bool:
    s = app_settings()
    return bool(s.get("client_id") and s.get("client_secret"))


def uses_app_access() -> bool:
    return app_settings()["access"] == "app"


# ------------------------------------------------------------------------------------------------------- HTTP plumbing
_transport: Optional[httpx.BaseTransport] = None  # tests put a MockTransport here


def _client(timeout: float = 60.0) -> httpx.Client:
    return httpx.Client(timeout=timeout, transport=_transport, follow_redirects=False)


def _basic() -> str:
    s = app_settings()
    return "Basic " + base64.b64encode(f"{s['client_id']}:{s['client_secret']}".encode()).decode()


# ------------------------------------------------------------------------------------------------------- user tokens
_states: Dict[str, Tuple[str, float]] = {}  # OAuth state -> (user key, created)
_lock = threading.Lock()


def _token_file(user_key: str) -> Path:
    return acc_dir() / "tokens" / f"{re.sub(r'[^A-Za-z0-9_-]', '_', user_key)}.json"


def login_url(user_key: str) -> str:
    if uses_app_access():
        raise AccError("This install uses the APS app's own access; no Autodesk sign-in is needed", 409)
    if not is_configured():
        raise AccError("Ask your admin to enter the APS app's Client ID and Secret first", 409)
    state = secrets.token_urlsafe(24)
    now = time.time()
    with _lock:
        for k in [k for k, (_, t) in _states.items() if now - t > 900]:
            _states.pop(k, None)
        _states[state] = (user_key, now)
    s = app_settings()
    q = {"response_type": "code", "client_id": s["client_id"], "redirect_uri": s.get("callback_url") or DEFAULT_CALLBACK,
         "scope": SCOPES, "state": state, "prompt": "login"}
    return f"{APS}/authentication/v2/authorize?{urlencode(q)}"


def finish_login(code: str, state: str, user_key: str) -> None:
    with _lock:
        owner = _states.pop(state, None)
    if not owner or owner[0] != user_key or time.time() - owner[1] > 900:
        raise AccError("This Autodesk sign-in link has expired or belongs to someone else. Start again from the ACC panel.", 400)
    s = app_settings()
    with _client() as c:
        r = c.post(f"{APS}/authentication/v2/token", headers={"Authorization": _basic()},
                   data={"grant_type": "authorization_code", "code": code,
                         "redirect_uri": s.get("callback_url") or DEFAULT_CALLBACK})
    if r.status_code != 200:
        raise AccError("Autodesk refused the sign-in (check the Client Secret and the callback URL on the APS app)", 502)
    _save_token(user_key, r.json())


def _save_token(user_key: str, t: Dict[str, Any]) -> None:
    _write(_token_file(user_key), {"access_token": t["access_token"], "refresh_token": t.get("refresh_token", ""),
                                   "expires_at": time.time() + int(t.get("expires_in", 3600)) - 60})


def logout(user_key: str) -> None:
    _token_file(user_key).unlink(missing_ok=True)


def is_connected(user_key: str) -> bool:
    if uses_app_access():
        return is_configured()
    return bool(_read(_token_file(user_key), {}).get("access_token"))


_app_token: Dict[str, Any] = {}


def app_access_token() -> str:
    """The APS app's own token (2-legged), kept in memory only."""
    if _app_token.get("expires_at", 0) > time.time():
        return _app_token["access_token"]
    if not is_configured():
        raise AccError("Ask your admin to enter the APS app's Client ID and Secret first", 409)
    with _client() as c:
        r = c.post(f"{APS}/authentication/v2/token", headers={"Authorization": _basic()},
                   data={"grant_type": "client_credentials", "scope": SCOPES})
    if r.status_code != 200:
        raise AccError("Autodesk refused the APS app (check the Client ID and Secret)", 502)
    j = r.json()
    _app_token.update(access_token=j["access_token"], expires_at=time.time() + int(j.get("expires_in", 3600)) - 60)
    return j["access_token"]


def access_token(user_key: str) -> str:
    if uses_app_access():
        return app_access_token()
    t = _read(_token_file(user_key), {}) or {}
    if not t.get("access_token"):
        raise AccError("Sign in to Autodesk first (ACC panel → Connect)", 409)
    if t.get("expires_at", 0) > time.time():
        return t["access_token"]
    if not t.get("refresh_token") or not is_configured():
        raise AccError("Your Autodesk sign-in has expired. Connect again.", 409)
    with _client() as c:
        r = c.post(f"{APS}/authentication/v2/token", headers={"Authorization": _basic()},
                   data={"grant_type": "refresh_token", "refresh_token": t["refresh_token"], "scope": SCOPES})
    if r.status_code != 200:
        logout(user_key)
        raise AccError("Your Autodesk sign-in has expired. Connect again.", 409)
    _save_token(user_key, r.json())
    return r.json()["access_token"]


def aps_get(user_key: str, path: str, params: Optional[Dict[str, Any]] = None, ok=(200,)) -> httpx.Response:
    with _client() as c:
        r = c.get(path if path.startswith("http") else APS + path, params=params,
                  headers={"Authorization": f"Bearer {access_token(user_key)}"})
    if r.status_code in ok:
        return r
    if r.status_code in (401,):
        raise AccError("Autodesk did not accept your sign-in. Connect again.", 409)
    if r.status_code == 403:
        raise AccError("You (or the APS app) have no access to this in ACC. Ask the ACC account admin to add the app "
                       "under Account Admin → Custom Integrations, and check your folder permissions.", 502)
    if r.status_code == 404:
        raise AccError("Not found in ACC (it may have been moved or deleted)", 404)
    if r.status_code not in ok:
        raise AccError(f"ACC answered {r.status_code}", 502)
    return r


# --------------------------------------------------------------------------------------------------- browsing ACC Docs
def _ext(name: str) -> str:
    n = (name or "").lower()
    return n[n.rfind("."):] if "." in n else ""


def hubs(user_key: str) -> List[Dict[str, Any]]:
    d = aps_get(user_key, "/project/v1/hubs").json().get("data", [])
    return [{"id": h["id"], "name": h["attributes"].get("name", ""), "region": h["attributes"].get("region", "US")} for h in d]


def projects(user_key: str, hub_id: str) -> List[Dict[str, Any]]:
    out, url, params = [], f"/project/v1/hubs/{quote(hub_id, safe='')}/projects", {"page[limit]": 200}
    while url:
        j = aps_get(user_key, url, params).json()
        out += [{"id": p["id"], "name": p["attributes"].get("name", "")} for p in j.get("data", [])]
        url, params = (j.get("links", {}).get("next") or {}).get("href"), None
    return sorted(out, key=lambda p: p["name"].lower())


def top_folders(user_key: str, hub_id: str, acc_project: str) -> List[Dict[str, Any]]:
    j = aps_get(user_key, f"/project/v1/hubs/{quote(hub_id, safe='')}/projects/{quote(acc_project, safe='')}/topFolders").json()
    return [{"id": f["id"], "name": f["attributes"].get("displayName") or f["attributes"].get("name", ""), "kind": "folder"}
            for f in j.get("data", []) if not f["attributes"].get("hidden")]


def folder_contents(user_key: str, acc_project: str, folder_id: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    url = f"/data/v1/projects/{quote(acc_project, safe='')}/folders/{quote(folder_id, safe='')}/contents"
    params: Optional[Dict[str, Any]] = {"page[limit]": 200}
    while url:
        j = aps_get(user_key, url, params).json()
        versions = {v["id"]: v for v in j.get("included", []) if v.get("type") == "versions"}
        for e in j.get("data", []):
            a = e.get("attributes", {})
            if e["type"] == "folders":
                if not a.get("hidden"):
                    out.append({"id": e["id"], "name": a.get("displayName") or a.get("name", ""), "kind": "folder"})
                continue
            name = a.get("displayName", "")
            tip = ((e.get("relationships", {}).get("tip") or {}).get("data") or {}).get("id")
            v = versions.get(tip, {})
            va = v.get("attributes", {})
            ext = _ext(name)
            out.append({"id": e["id"], "name": name, "kind": "geometry" if ext in GEOMETRY_EXT else "params" if ext in PARAM_EXT else "other",
                        "version_id": tip, "version": va.get("versionNumber"), "size": va.get("storageSize"),
                        "modified": va.get("lastModifiedTime")})
        url, params = (j.get("links", {}).get("next") or {}).get("href"), None
    out.sort(key=lambda x: (x["kind"] != "folder", x["name"].lower()))
    return out


def tip_version(user_key: str, acc_project: str, item_id: str) -> Dict[str, Any]:
    return aps_get(user_key, f"/data/v1/projects/{quote(acc_project, safe='')}/items/{quote(item_id, safe='')}/tip").json()["data"]


def download_version(user_key: str, version: Dict[str, Any], dest: Path, max_bytes: int) -> int:
    """Download the file of a version (OSS signed S3 URL). Returns the size."""
    sid = (((version.get("relationships") or {}).get("storage") or {}).get("data") or {}).get("id", "")
    m = re.match(r"urn:adsk\.objects:os\.object:([^/]+)/(.+)$", sid)
    if not m:
        raise AccError("This ACC version has no downloadable file", 409)
    j = aps_get(user_key, f"/oss/v2/buckets/{m.group(1)}/objects/{quote(m.group(2), safe='')}/signeds3download").json()
    url = j.get("url")
    if not url:
        raise AccError("ACC did not give a download link", 502)
    size = 0
    dest.parent.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=600.0, transport=_transport) as c, c.stream("GET", url) as r:  # signed S3 URL: no token sent
        if r.status_code != 200:
            raise AccError(f"Download failed ({r.status_code})", 502)
        with open(dest, "wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                size += len(chunk)
                if size > max_bytes:
                    raise AccError(f"The file is larger than the upload limit ({max_bytes // (1024 * 1024)} MB)", 413)
                f.write(chunk)
    return size


# ------------------------------------------------------------------------------------- NWD / NWC properties (derivative)
def _md_base(region: str) -> str:
    r = (region or "US").upper()
    return f"{APS}/modelderivative/v2/regions/eu/designdata" if r in ("EMEA", "EU") else f"{APS}/modelderivative/v2/designdata"


def derivative_urn(version: Dict[str, Any]) -> str:
    urn = (((version.get("relationships") or {}).get("derivatives") or {}).get("data") or {}).get("id")
    if not urn:
        urn = base64.urlsafe_b64encode(version["id"].encode()).decode().rstrip("=")
    return urn


def read_properties(user_key: str, version: Dict[str, Any], region: str,
                    progress: Callable[[str], None] = lambda s: None, wait: float = 5.0, tries: int = 60) -> List[Dict[str, Any]]:
    """All objects with properties of the 3D view ACC made for this file. Waits while Autodesk prepares the data
    (202); never posts a translation job."""
    base, urn = _md_base(region), derivative_urn(version)
    meta = aps_get(user_key, f"{base}/{urn}/metadata", ok=(200, 404))
    if meta.status_code == 404:
        raise AccError("ACC has not prepared this file for viewing yet. Open it once in ACC Docs, wait until it shows, then try again.", 409)
    views = meta.json().get("data", {}).get("metadata", [])
    view = next((v for v in views if v.get("role") == "3d" and v.get("isMasterView")), None) or \
        next((v for v in views if v.get("role") == "3d"), None)
    if not view:
        raise AccError("This file has no 3D view in ACC", 409)
    for i in range(tries):
        r = aps_get(user_key, f"{base}/{urn}/metadata/{view['guid']}/properties", {"forceget": "true"}, ok=(200, 202, 413))
        if r.status_code == 200:
            return r.json().get("data", {}).get("collection", [])
        if r.status_code == 413:
            return _read_properties_paged(user_key, base, urn, view["guid"], progress)
        progress("Autodesk is preparing the parameters…")
        time.sleep(wait)
    raise AccError("Autodesk is still preparing the parameters. Try again in a few minutes.", 504)


def _read_properties_paged(user_key: str, base: str, urn: str, guid: str, progress: Callable[[str], None]) -> List[Dict[str, Any]]:
    tree = aps_get(user_key, f"{base}/{urn}/metadata/{guid}", {"forceget": "true"}).json()
    ids: List[int] = []

    def walk(nodes):
        for n in nodes or []:
            ids.append(n["objectid"])
            walk(n.get("objects"))
    walk(tree.get("data", {}).get("objects"))
    out: List[Dict[str, Any]] = []
    with _client(120.0) as c:
        for i in range(0, len(ids), 1000):
            body = {"query": {"$in": ["objectid"] + ids[i:i + 1000]}, "pagination": {"offset": 0, "limit": 1000}}
            r = c.post(f"{base}/{urn}/metadata/{guid}/properties:query", json=body,
                       headers={"Authorization": f"Bearer {access_token(user_key)}"})
            if r.status_code != 200:
                raise AccError(f"Reading parameters failed ({r.status_code})", 502)
            out += r.json().get("data", {}).get("collection", [])
            progress(f"Read {len(out):,} of {len(ids):,} objects")
    return out


def property_db_info(user_key: str, version: Dict[str, Any], region: str) -> Optional[Dict[str, Any]]:
    """The properties.db that ACC's translation holds: {"urn", "size", "url", "cookies"} (signed for a short time)."""
    base, urn = _md_base(region), derivative_urn(version)
    r = aps_get(user_key, f"{base}/{urn}/manifest", ok=(200, 404))
    if r.status_code == 404:
        return None
    found: List[str] = []

    def walk(n):
        for c in (n.get("derivatives") or []) + (n.get("children") or []):
            if c.get("role") == "Autodesk.CloudPlatform.PropertyDatabase" and c.get("urn"):
                found.append(c["urn"])
            walk(c)
    walk(r.json())
    if not found:
        return None
    with _client() as c:
        s = c.get(f"{base}/{urn}/manifest/{quote(found[0], safe='')}/signedcookies",
                  headers={"Authorization": f"Bearer {access_token(user_key)}"})
    if s.status_code != 200:
        return None
    j = s.json()
    cookies = {k: v for k, v in s.cookies.items()}
    return {"urn": found[0], "size": int(j.get("size") or 0), "url": j.get("url"), "cookies": cookies}


def download_property_db(info: Dict[str, Any], dest: Path, progress: Callable[[str], None] = lambda s: None,
                         max_bytes: int = 64 * 1024 ** 3) -> int:
    """Stream the properties.db (signed CloudFront cookies; no token sent) to dest. Gzip is unpacked."""
    tmp = dest.with_suffix(".download")
    size, last = 0, 0
    total = info.get("size") or 0
    with httpx.Client(timeout=httpx.Timeout(60.0, read=600.0), transport=_transport, cookies=info["cookies"]) as c, \
            c.stream("GET", info["url"]) as r:
        if r.status_code != 200:
            raise AccError(f"Downloading the parameter database failed ({r.status_code})", 502)
        with open(tmp, "wb") as f:
            for chunk in r.iter_bytes(4 << 20):
                size += len(chunk)
                if size > max_bytes:
                    raise AccError("The parameter database is larger than 64 GB", 413)
                f.write(chunk)
                if size - last >= 100 * 1024 * 1024:
                    last = size
                    progress(f"Downloading the parameter database: {size / 1024 ** 3:.1f}" + (f" of {total / 1024 ** 3:.1f} GB" if total else " GB"))
    with open(tmp, "rb") as f:
        head = f.read(16)
    if head[:2] == b"\x1f\x8b":
        progress("Unpacking the parameter database…")
        plain = dest.with_suffix(".unpack")
        with gzip.open(tmp, "rb") as src, open(plain, "wb") as out:
            while True:
                b = src.read(8 << 20)
                if not b:
                    break
                out.write(b)
        tmp.unlink(missing_ok=True)
        tmp = plain
    elif not head.startswith(b"SQLite format 3"):
        tmp.unlink(missing_ok=True)
        raise AccError("ACC returned something that is not a parameter database", 502)
    tmp.replace(dest)
    return size


# --------------------------------------------------------------------------------------------------- GlobalId linking
_B64 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"
RE_IFC = re.compile(r"^[0-3][0-9A-Za-z_$]{21}$")
RE_GUID = re.compile(r"^\{?([0-9a-fA-F]{8})-?([0-9a-fA-F]{4})-?([0-9a-fA-F]{4})-?([0-9a-fA-F]{4})-?([0-9a-fA-F]{12})\}?$")
RE_UNIQ = re.compile(r"^([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})-([0-9a-fA-F]{8})$")


def compress_guid(hex32: str) -> str:
    """32 hex digits → 22-character IFC GlobalId (same as ifcopenshell.guid.compress)."""
    n = int(hex32, 16)
    chars = []
    for _ in range(22):
        chars.append(_B64[n & 63])
        n >>= 6
    return "".join(reversed(chars))


def guid_to_ifc(text: str) -> Optional[str]:
    m = RE_GUID.match(text.strip())
    return compress_guid("".join(m.groups())) if m else None


def revit_uniqueid_to_ifc(unique_id: str) -> Optional[str]:
    """Revit UniqueId (episode GUID + '-' + 8 hex element id) → the IFC GlobalId Revit's IFC export writes."""
    m = RE_UNIQ.match(unique_id.strip())
    if not m:
        return None
    ep = m.group(1).replace("-", "")
    last = int(ep[-8:], 16) ^ int(m.group(2), 16)
    return compress_guid(ep[:-8] + f"{last:08x}")


_ID_NAMES = {"element id", "elementid", "id", "revit element id", "element_id"}
_SRC_NAMES = {"source file", "source file name", "source", "file name"}


def candidates(obj: Dict[str, Any]) -> Tuple[List[Tuple[str, str]], Optional[str], Optional[str]]:
    """(GlobalId candidates as (gid, how), Revit element id, source file) for one derivative object."""
    out: List[Tuple[str, str]] = []
    eid = src = None
    values: List[Tuple[str, str, Any]] = [("", "externalId", obj.get("externalId"))]
    for cat, props in (obj.get("properties") or {}).items():
        if isinstance(props, dict):
            values += [(cat, k, v) for k, v in props.items()]
    for cat, k, v in values:
        if not isinstance(v, str):
            if isinstance(v, (int, float)) and k.lower() in _ID_NAMES and cat.lower() in ("element", "revit element", "item", "element properties"):
                eid = eid or str(int(v))
            continue
        s = v.strip()
        kl = k.lower()
        if RE_IFC.match(s) and ("guid" in kl or "globalid" in kl or "ifc" in kl):
            out.append((s, "IFC GlobalId"))
        elif RE_UNIQ.match(s):
            g = revit_uniqueid_to_ifc(s)
            if g:
                out.append((g, "Revit UniqueId"))
        elif RE_GUID.match(s):
            g = guid_to_ifc(s)
            if g:
                out.append((g, "GUID"))
        elif kl in _ID_NAMES and re.fullmatch(r"\d{1,10}", s) and cat.lower() in ("element", "revit element", "item", "element properties"):
            eid = eid or s
        elif kl in _SRC_NAMES and cat.lower() in ("item", "element", ""):
            src = src or s
    return out, eid, src


def _stem(name: str) -> str:
    n = (name or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
    n = re.sub(r"\.(rvt|nwc|nwd|ifc|dwg)$", "", n)
    return re.sub(r"[^a-z0-9]", "", n)


def match(objects: Iterable[Any], ifc_models: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Link NWD objects to IFC elements.
    objects: dicts (key = position) or (key, object, number of parameters) from iter_db_objects.
    ifc_models: [{"model_id", "name", "global_ids": set, "tags": {tag: global_id}}].
    Returns {"links": {model_id: {global_id: key}}, "stats": {...}, "unmatched": [...]}"""
    where: Dict[str, int] = {}
    for m in ifc_models:
        for g in m["global_ids"]:
            where.setdefault(g, m["model_id"])
    links: Dict[int, Dict[str, int]] = {m["model_id"]: {} for m in ifc_models}
    nprops: Dict[Tuple[int, str], int] = {}
    how_count: Dict[str, int] = {}
    unmatched: List[Dict[str, Any]] = []
    with_props = n_unmatched = 0
    n_objects = 0
    for i, item in enumerate(objects):
        n_objects += 1
        if isinstance(item, tuple):
            i, o, n = item
        else:
            o = item
            n = sum(len(v) for v in (o.get("properties") or {}).values() if isinstance(v, dict))
        if n == 0:
            continue
        with_props += 1
        cands, eid, src = candidates(o)
        hit = None
        for g, how in cands:
            if g in where:
                hit = (where[g], g, how)
                break
        if hit is None and eid:
            pool = ifc_models
            if len(ifc_models) > 1 and src:
                s = _stem(src)
                pool = [m for m in ifc_models if s and (s in _stem(m["name"]) or _stem(m["name"]) in s)] or []
            found = [(m["model_id"], m["tags"][eid]) for m in pool if eid in m.get("tags", {})]
            if len(found) == 1:
                hit = (found[0][0], found[0][1], "Revit Element ID = IFC Tag")
        if hit is None:
            n_unmatched += 1
            if len(unmatched) < 200:
                unmatched.append({"name": o.get("name", ""), "source": src or "", "element_id": eid or "",
                                  "had_guid": bool(cands)})
            continue
        mid, g, how = hit
        key = (mid, g)
        if key in nprops and nprops[key] >= n:  # keep the object with the most parameters
            continue
        if key not in nprops:
            how_count[how] = how_count.get(how, 0) + 1
        nprops[key] = n
        links[mid][g] = i
    total_ifc = sum(len(m["global_ids"]) for m in ifc_models)
    linked = sum(len(v) for v in links.values())
    return {"links": {str(k): v for k, v in links.items()},
            "stats": {"nwd_objects": n_objects, "nwd_with_parameters": with_props, "ifc_elements": total_ifc,
                      "linked_ifc_elements": linked, "linked_pct": round(100.0 * linked / total_ifc, 1) if total_ifc else 0.0,
                      "by_method": how_count, "unmatched_nwd": n_unmatched},
            "unmatched": unmatched}


def ifc_tags(ifc_path: Path) -> Dict[str, str]:
    """IFC Tag (Revit element id) → GlobalId, read with ifcopenshell."""
    import ifcopenshell
    f = ifcopenshell.open(str(ifc_path))
    out: Dict[str, str] = {}
    dup = set()
    for e in f.by_type("IfcElement"):
        t = (getattr(e, "Tag", None) or "").strip()
        if not t:
            continue
        if t in out:
            dup.add(t)
        out[t] = e.GlobalId
    for t in dup:
        out.pop(t, None)
    return out


# ------------------------------------------------------------------------------------------------- link sets (storage)
def _links_file(project_id: int) -> Path:
    return acc_dir() / "projects" / str(int(project_id)) / "links.json"


def list_links(project_id: int) -> List[Dict[str, Any]]:
    return _read(_links_file(project_id), []) or []


def save_links(project_id: int, links: List[Dict[str, Any]]) -> None:
    _write(_links_file(project_id), links)


def get_link(project_id: int, link_id: str) -> Dict[str, Any]:
    for x in list_links(project_id):
        if x["id"] == link_id:
            return x
    raise AccError("Link set not found", 404)


def update_link(project_id: int, link_id: str, **changes) -> Dict[str, Any]:
    with _lock:
        links = list_links(project_id)
        for x in links:
            if x["id"] == link_id:
                x.update(changes)
                save_links(project_id, links)
                return x
    raise AccError("Link set not found", 404)


def new_link(project_id: int, name: str, hub: Dict[str, Any], acc_project: Dict[str, Any],
             geometry: List[Dict[str, Any]], params: Optional[Dict[str, Any]], created_by: str,
             folder: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """geometry: IFC files. params: optional NWD/NWC (parameters linked by GlobalId). folder: optional ACC folder to
    follow, so IFC files added to it later are imported too."""
    name = (name or "").strip()
    if not 1 <= len(name) <= 120:
        raise AccError("Give the link set a name (up to 120 characters)")
    if len(geometry) > 60 or (not geometry and not folder):
        raise AccError("Choose 1 to 60 IFC files, or follow a folder")
    if any(_ext(g.get("name", "")) not in GEOMETRY_EXT for g in geometry):
        raise AccError("Geometry files must be .ifc")
    if params is not None and _ext(params.get("name", "")) not in PARAM_EXT:
        raise AccError("The parameter file must be .nwd or .nwc")
    link = {"id": uuid.uuid4().hex[:12], "name": name, "created_by": created_by, "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "hub": {"id": hub["id"], "name": hub.get("name", ""), "region": hub.get("region", "US")},
            "acc_project": {"id": acc_project["id"], "name": acc_project.get("name", "")},
            "geometry": [{"item_id": g["id"], "name": g["name"], "version": None, "model_id": None} for g in geometry],
            "params": {"item_id": params["id"], "name": params["name"], "version": None} if params is not None else None,
            "folder": {"id": folder["id"], "name": folder.get("name", "")} if folder else None,
            "state": {"geometry": "not imported", "params": "not read" if params is not None else "none", "message": ""}}
    with _lock:
        links = list_links(project_id)
        if len(links) >= 30:
            raise AccError("Up to 30 link sets per project")
        links.append(link)
        save_links(project_id, links)
    return link


def delete_link(project_id: int, link_id: str) -> None:
    with _lock:
        links = [x for x in list_links(project_id) if x["id"] != link_id]
        save_links(project_id, links)
    for f in _props_dir(project_id).glob(f"{link_id}.*"):
        f.unlink(missing_ok=True)


# ------------------------------------------------------------------------------------------- parameter + link caches
# Every link set keeps its NWD/NWC parameters in a SQLite file with Autodesk's property-database layout
# (_objects_id, _objects_attr, _objects_val, _objects_eav):
#   * big models: the properties.db that ACC's translation already holds, downloaded as is (it can be many GB);
#   * small models: written here from the Model Derivative "properties" JSON.
# Linking scans only the ID-like attributes; afterwards the parameters of the LINKED objects are copied into a small
# <link>.params.db, which the element panel reads (fast, whatever the size of the full database).
BIG_DB_BYTES = 300 * 1024 * 1024  # above this, download properties.db instead of asking for the JSON


def _props_dir(project_id: int) -> Path:
    d = acc_dir() / "projects" / str(int(project_id)) / "props"
    d.mkdir(parents=True, exist_ok=True)
    return d


def full_db_path(project_id: int, link_id: str) -> Path:
    return _props_dir(project_id) / f"{link_id}.props.db"


def params_db_path(project_id: int, link_id: str) -> Path:
    return _props_dir(project_id) / f"{link_id}.params.db"


def objects_to_db(objects: List[Dict[str, Any]], dest: Path) -> None:
    """Model Derivative JSON objects → SQLite in Autodesk's property-database layout."""
    tmp = dest.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    try:
        con.executescript("""
            CREATE TABLE _objects_id (id INTEGER PRIMARY KEY, external_id TEXT, viewable_id TEXT);
            CREATE TABLE _objects_attr (id INTEGER PRIMARY KEY, name TEXT, category TEXT, data_type INTEGER,
                data_type_context TEXT, description TEXT, display_name TEXT, flags INTEGER, display_precision INTEGER);
            CREATE TABLE _objects_val (id INTEGER PRIMARY KEY, value);
            CREATE TABLE _objects_eav (id INTEGER PRIMARY KEY, entity_id INTEGER, attribute_id INTEGER, value_id INTEGER);""")
        attrs: Dict[Tuple[str, str], int] = {}
        vals: Dict[Any, int] = {}

        def attr(cat: str, name: str) -> int:
            k = (cat, name)
            if k not in attrs:
                attrs[k] = len(attrs) + 1
                con.execute("INSERT INTO _objects_attr (id, name, category, display_name, flags) VALUES (?,?,?,?,0)", (attrs[k], name, cat, name))
            return attrs[k]

        def val(v: Any) -> int:
            if not isinstance(v, (str, int, float)) or isinstance(v, bool):
                v = json.dumps(v) if not isinstance(v, bool) else int(v)
            k = (type(v).__name__, v)
            if k not in vals:
                vals[k] = len(vals) + 1
                con.execute("INSERT INTO _objects_val (id, value) VALUES (?,?)", (vals[k], v))
            return vals[k]

        rows = []
        for i, o in enumerate(objects):
            dbid = int(o.get("objectid") or (i + 1))
            con.execute("INSERT OR REPLACE INTO _objects_id (id, external_id) VALUES (?,?)", (dbid, o.get("externalId")))
            if o.get("name"):
                rows.append((dbid, attr("__name__", "name"), val(o["name"])))
            for cat, props in (o.get("properties") or {}).items():
                if isinstance(props, dict):
                    for k, v in props.items():
                        if v is not None:
                            rows.append((dbid, attr(cat, k), val(v)))
            if len(rows) > 50000:
                con.executemany("INSERT INTO _objects_eav (entity_id, attribute_id, value_id) VALUES (?,?,?)", rows)
                rows = []
        con.executemany("INSERT INTO _objects_eav (entity_id, attribute_id, value_id) VALUES (?,?,?)", rows)
        con.commit()
    finally:
        con.close()
    tmp.replace(dest)


def _ro(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    con.execute("PRAGMA temp_store = MEMORY")
    con.execute("PRAGMA cache_size = -200000")  # about 200 MB page cache
    return con


def _attr_label(name: Optional[str], display: Optional[str]) -> str:
    return (display or name or "").strip()


def _is_id_attr(cat: str, label: str) -> bool:
    c, k = (cat or "").lower(), label.lower()
    if c.startswith("__"):
        return c == "__name__"
    return ("guid" in k or "globalid" in k or "uniqueid" in k or "unique id" in k or k.startswith("ifc")
            or (k in _ID_NAMES and c in ("element", "revit element", "item", "element properties"))
            or (k in _SRC_NAMES and c in ("item", "element", "")))


def iter_db_objects(path: Path, progress: Callable[[str], None] = lambda s: None) -> Iterable[Tuple[int, Dict[str, Any], int]]:
    """(dbid, object with only its ID-like properties, how many of them) for every object that has any."""
    con = _ro(path)
    try:
        attrs = {}
        for aid, name, cat, disp in con.execute("SELECT id, name, category, display_name FROM _objects_attr"):
            label = _attr_label(name, disp)
            if _is_id_attr(cat or "", label):
                attrs[aid] = (cat or "", label)
        if not attrs:
            return
        progress("Scanning the parameter database for GUIDs and element IDs…")
        con.execute("CREATE TEMP TABLE want (aid INTEGER PRIMARY KEY)")
        con.executemany("INSERT INTO temp.want VALUES (?)", [(a,) for a in attrs])
        objs: Dict[int, Dict[str, Any]] = {}
        n = 0
        for eid, aid, value in con.execute(
                "SELECT e.entity_id, e.attribute_id, v.value FROM _objects_eav e JOIN temp.want w ON w.aid = e.attribute_id "
                "JOIN _objects_val v ON v.id = e.value_id"):
            cat, label = attrs[aid]
            o = objs.setdefault(eid, {"name": "", "properties": {}})
            if cat == "__name__":
                o["name"] = value if isinstance(value, str) else str(value)
            else:
                o["properties"].setdefault(cat, {})[label] = value
            n += 1
            if n % 2_000_000 == 0:
                progress(f"Scanned {n:,} values…")
        ext = {}
        ids = [k for k, o in objs.items() if o["properties"]]
        for i in range(0, len(ids), 900):
            chunk = ids[i:i + 900]
            for oid, x in con.execute(f"SELECT id, external_id FROM _objects_id WHERE id IN ({','.join('?' * len(chunk))})", chunk):
                ext[oid] = x.decode("utf-8", "replace") if isinstance(x, bytes) else x
        for k in ids:
            o = objs[k]
            o["externalId"] = ext.get(k)
            yield k, o, sum(len(v) for v in o["properties"].values())
    finally:
        con.close()


def build_params_db(full: Path, dest: Path, dbids: Iterable[int]) -> int:
    """Copy every visible parameter of the linked objects into a small SQLite (dbid, category, name, value)."""
    tmp = dest.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    out = sqlite3.connect(tmp)
    con = _ro(full)
    n = 0
    try:
        out.executescript("CREATE TABLE obj (dbid INTEGER PRIMARY KEY, name TEXT);"
                          "CREATE TABLE prop (dbid INTEGER, category TEXT, name TEXT, value);"
                          "CREATE INDEX ix_prop_dbid ON prop(dbid);")
        con.execute("CREATE TEMP TABLE linked (dbid INTEGER PRIMARY KEY)")
        con.executemany("INSERT OR IGNORE INTO temp.linked VALUES (?)", [(int(d),) for d in dbids])
        rows = []
        for eid, cat, name, disp, flags, value in con.execute(
                "SELECT e.entity_id, a.category, a.name, a.display_name, a.flags, v.value FROM _objects_eav e "
                "JOIN temp.linked l ON l.dbid = e.entity_id JOIN _objects_attr a ON a.id = e.attribute_id "
                "JOIN _objects_val v ON v.id = e.value_id"):
            cat = cat or ""
            if cat == "__name__":
                out.execute("INSERT OR REPLACE INTO obj VALUES (?,?)", (eid, value))
                continue
            if cat.startswith("__") or (flags or 0) & 1 or isinstance(value, bytes):
                continue
            rows.append((eid, cat or "Other", _attr_label(name, disp), value))
            if len(rows) >= 50000:
                out.executemany("INSERT INTO prop VALUES (?,?,?,?)", rows)
                n += len(rows)
                rows = []
        out.executemany("INSERT INTO prop VALUES (?,?,?,?)", rows)
        n += len(rows)
        out.commit()
    finally:
        con.close()
        out.close()
    tmp.replace(dest)
    return n


def save_match(project_id: int, link_id: str, result: Dict[str, Any]) -> None:
    _write(_props_dir(project_id) / f"{link_id}.match.json", result)


def load_match(project_id: int, link_id: str) -> Optional[Dict[str, Any]]:
    return _read(_props_dir(project_id) / f"{link_id}.match.json")


def element_parameters(project_id: int, model_id: int, global_id: str) -> List[Dict[str, Any]]:
    """NWD parameters of an IFC element, from every link set of the project that links it."""
    out = []
    for link in list_links(project_id):
        res = load_match(project_id, link["id"])
        p = params_db_path(project_id, link["id"])
        if not link.get("params") or not res or not p.exists():
            continue
        dbid = res["links"].get(str(model_id), {}).get(global_id)
        if dbid is None:
            continue
        con = _ro(p)
        try:
            row = con.execute("SELECT name FROM obj WHERE dbid = ?", (int(dbid),)).fetchone()
            groups: Dict[str, Dict[str, Any]] = {}
            for cat, name, value in con.execute("SELECT category, name, value FROM prop WHERE dbid = ? ORDER BY rowid", (int(dbid),)):
                groups.setdefault(cat, {})[name] = value
        finally:
            con.close()
        out.append({"link": link["name"], "file": link["params"]["name"], "version": link["params"].get("version"),
                    "object": (row[0] if row else "") or "", "groups": groups})
    return out


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
