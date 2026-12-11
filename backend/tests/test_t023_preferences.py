"""T-023: Server-side per-user language & Arabic-Indic numeral preferences tests."""
from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient

from app.auth import create_user_session, hash_password
from app.database import get_engine, get_session_factory
from app.main import app
from app.models import Organisation, User


def test_user_preferences_migration_single_head_and_downgrade():
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1
    assert any(r.revision == "f3b4c5d6e7a8" for r in script.walk_revisions())

    assert "user_preferences" in sa.inspect(get_engine()).get_table_names()
    command.stamp(cfg, "e2a3b4c5d6f7")
    command.upgrade(cfg, "f3b4c5d6e7a8")
    assert "user_preferences" in sa.inspect(get_engine()).get_table_names()

    command.downgrade(cfg, "e2a3b4c5d6f7")
    assert "user_preferences" not in sa.inspect(get_engine()).get_table_names()

    command.upgrade(cfg, "f3b4c5d6e7a8")
    assert "user_preferences" in sa.inspect(get_engine()).get_table_names()


@pytest.fixture()
def auth_env(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    db = get_session_factory()()
    try:
        org = Organisation(name="Test Firm T023")
        db.add(org)
        db.flush()
        u1 = User(username="viewer_ar_t023", password_hash=hash_password("pw"), role="viewer", org_id=org.id)
        u2 = User(username="editor_en_t023", password_hash=hash_password("pw"), role="editor", org_id=org.id)
        db.add_all([u1, u2])
        db.commit()
        s1 = create_user_session(db, u1)
        s2 = create_user_session(db, u2)
        yield {
            "u1": (s1.id, s1.csrf_token),
            "u2": (s2.id, s2.csrf_token),
        }
    finally:
        db.close()


def _client_for(sess_pair):
    sid, csrf = sess_pair
    c = TestClient(app)
    c.cookies.set("session_id", sid)
    return c, {"X-CSRF-Token": csrf}


def test_preferences_persisted_per_user_and_validated(auth_env):
    c1, h1 = _client_for(auth_env["u1"])
    c2, h2 = _client_for(auth_env["u2"])

    # Defaults before setting
    assert c1.get("/api/preferences").json() == {"lang": None, "arabic_indic_digits": False}

    # Viewer updates own language + Arabic-Indic digits
    r = c1.patch("/api/preferences", json={"lang": "ar", "arabic_indic_digits": True}, headers=h1)
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "lang": "ar", "arabic_indic_digits": True}

    # Reload / GET returns persisted value for user 1 only
    assert c1.get("/api/preferences").json() == {"lang": "ar", "arabic_indic_digits": True}
    assert c2.get("/api/preferences").json() == {"lang": None, "arabic_indic_digits": False}

    # Switching back to English updates cleanly
    r2 = c1.patch("/api/preferences", json={"lang": "en", "arabic_indic_digits": False}, headers=h1)
    assert r2.status_code == 200
    assert c1.get("/api/preferences").json() == {"lang": "en", "arabic_indic_digits": False}

    # Invalid language is rejected (422)
    bad = c1.patch("/api/preferences", json={"lang": "fr"}, headers=h1)
    assert bad.status_code == 422

    # Unauthenticated is rejected (401)
    anon = TestClient(app)
    assert anon.get("/api/preferences").status_code == 401
