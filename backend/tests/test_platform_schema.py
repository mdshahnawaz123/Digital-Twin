"""Platform: `alembic upgrade head` alone must build exactly the schema of the models (a hosted database is
built by migrations, not by start-up create_all). A model change without a migration fails here."""
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent


def _alembic(args, url):
    env = {**os.environ, "MT_DATABASE_URL": url}
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env, capture_output=True, text=True)


def test_migrations_alone_build_the_model_schema(tmp_path):
    url = f"sqlite:///{(tmp_path / 'fresh.sqlite').as_posix()}"
    up = _alembic(["upgrade", "head"], url)
    assert up.returncode == 0, up.stderr[-2000:]
    check = _alembic(["check"], url)
    assert check.returncode == 0 and "No new upgrade operations detected" in check.stdout + check.stderr, (check.stdout + check.stderr)[-3000:]
