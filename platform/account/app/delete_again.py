"""After going back to a backup of ArchiTwin Concept or ArchiTwin Hub: data of people who deleted their account since then is there again.
This asks both apps to delete it once more. It can be run at any time; it touches only accounts that are already closed.

    docker compose exec account python -m app.delete_again
"""
import sys

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import load_settings
from .db import ClosedAccount, make_engine
from .service import host_header


def run(s, engine, post) -> int:
    """Gives how many answers were missing."""
    missing = 0
    with Session(engine) as db:
        closed = list(db.scalars(select(ClosedAccount.user_id)))
    for uid in closed:
        for base in s.app_internal_urls:
            try:
                ok = post(f"{base}/internal/delete-user", json={"user_id": uid}, headers={"X-Service-Key": s.service_key, **host_header(s, base)}, timeout=60).status_code == 200
            except httpx.HTTPError:
                ok = False
            missing += not ok
    print(f"{len(closed)} closed accounts, {missing} answers missing" + (": run it again" if missing else ""))
    return missing


if __name__ == "__main__":
    settings = load_settings()
    sys.exit(1 if run(settings, make_engine(settings.database_url), httpx.post) else 0)
