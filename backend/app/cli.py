"""Masterplan Twin - Command Line Interface (CLI).

Commands:
- `create-admin --username <name>`: Create or update an admin user prompting for password interactively.
- `backup [--output-dir <path>]`: Online backup of SQLite DB, uploads, and frags into a timestamped zip.
- `restore <zip_file> [--yes] [--force]`: Restore database and files from backup archive.
"""

import sys
import os
import json
import sqlite3
import zipfile
import shutil
import tempfile
import argparse
import getpass
from datetime import datetime
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.config import settings
from app.database import get_session_factory, get_engine
from app.models import Base, User
from app.auth import hash_password


def cmd_create_admin(args):
    """Interactive command to create or update an administrator account."""
    username = args.username.strip()
    if not username:
        print("Error: --username cannot be empty.")
        sys.exit(1)

    print(f"Creating administrator user '{username}'...")
    if getattr(args, "password", None):
        p1 = args.password
    else:
        p1 = getpass.getpass("Enter password: ")
        if not p1:
            print("Error: Password cannot be empty.")
            sys.exit(1)

        p2 = getpass.getpass("Confirm password: ")
        if p1 != p2:
            print("Error: Passwords do not match.")
            sys.exit(1)

    # Ensure DB tables exist
    settings.ensure_directories()
    engine = get_engine()
    Base.metadata.create_all(engine)

    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        user = db.query(User).filter(User.username == username).first()
        pw_hash = hash_password(p1)
        if user:
            user.password_hash = pw_hash
            user.role = "admin"
            user.failed_login_attempts = 0
            user.locked_until = None
            db.commit()
            print(f"Success: Updated existing user '{username}' to role 'admin' with new password.")
        else:
            new_user = User(
                username=username,
                password_hash=pw_hash,
                role="admin",
                created_at=datetime.utcnow(),
                failed_login_attempts=0,
                locked_until=None,
            )
            db.add(new_user)
            db.commit()
            print(f"Success: Created new admin user '{username}'.")
    finally:
        db.close()


def cmd_backup(args):
    """Creates a timestamped zip archive containing SQLite DB, uploads, and frags."""
    if not settings.is_sqlite:
        print("Error: this backup/restore handles the local SQLite database only. For a server database (PostgreSQL) "
              "use the server's own backup (pg_dump / pg_restore) plus a copy of the data folder.")
        sys.exit(2)
    settings.ensure_directories()
    output_dir = Path(args.output_dir) if getattr(args, "output_dir", None) else settings.data_dir / "backups"
    output_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_filename = f"backup_{timestamp}.zip"
    backup_path = output_dir / backup_filename

    print(f"Creating backup archive: {backup_path}...")

    # 1. Online SQLite snapshot using Connection.backup()
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_db_path = Path(tmp_dir) / "masterplan.sqlite"
        if settings.database_path.exists():
            src_conn = sqlite3.connect(str(settings.database_path))
            dst_conn = sqlite3.connect(str(tmp_db_path))
            src_conn.backup(dst_conn)
            dst_conn.close()
            src_conn.close()

        # 2. Package into zipfile
        with zipfile.ZipFile(backup_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            if tmp_db_path.exists():
                zipf.write(tmp_db_path, arcname="db/masterplan.sqlite")

            # Uploads
            if settings.uploads_dir.exists():
                for root, _, files in os.walk(settings.uploads_dir):
                    for file in files:
                        fp = Path(root) / file
                        arcname = f"uploads/{fp.relative_to(settings.uploads_dir)}"
                        zipf.write(fp, arcname=arcname)

            # Frags
            if settings.frags_dir.exists():
                for root, _, files in os.walk(settings.frags_dir):
                    for file in files:
                        fp = Path(root) / file
                        arcname = f"frags/{fp.relative_to(settings.frags_dir)}"
                        zipf.write(fp, arcname=arcname)

            # Metadata
            meta = {
                "created_at": datetime.utcnow().isoformat(),
                "app_version": "0.1.0",
                "database": settings.database_path.name,
            }
            zipf.writestr("metadata.json", json.dumps(meta, indent=2))

    print(f"Success: Backup created at {backup_path} ({backup_path.stat().st_size} bytes).")
    return backup_path


def cmd_restore(args):
    """Restores database and file storage from backup archive."""
    if not settings.is_sqlite:
        print("Error: this backup/restore handles the local SQLite database only. For a server database (PostgreSQL) "
              "use the server's own backup (pg_dump / pg_restore) plus a copy of the data folder.")
        sys.exit(2)
    backup_file = Path(args.backup_zip)
    if not backup_file.exists():
        print(f"Error: Backup file '{backup_file}' does not exist.")
        sys.exit(1)

    # Check if database is currently locked / in-use by another process
    if settings.database_path.exists() and not getattr(args, "force", False):
        try:
            conn = sqlite3.connect(str(settings.database_path), timeout=0.5)
            cur = conn.cursor()
            cur.execute("BEGIN EXCLUSIVE")
            cur.execute("COMMIT")
            conn.close()
        except sqlite3.OperationalError:
            print(f"Error: Current database at {settings.database_path} is in use by another process. Use --force to proceed anyway.")
            sys.exit(1)

    if not getattr(args, "yes", False):
        confirm = input(f"Are you sure you want to restore from '{backup_file.name}'? Existing database and files will be replaced. (yes/no): ")
        if confirm.strip().lower() not in ("yes", "y"):
            print("Restore aborted.")
            return

    settings.ensure_directories()

    # Extract to temporary directory first
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        with zipfile.ZipFile(backup_file, "r") as zipf:
            zipf.extractall(tmp_path)

        # Restore DB
        db_src = tmp_path / "db" / "masterplan.sqlite"
        if db_src.exists():
            settings.database_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(db_src, settings.database_path)
            print(f"Restored database to {settings.database_path}")

        # Restore uploads
        uploads_src = tmp_path / "uploads"
        if uploads_src.exists():
            settings.uploads_dir.mkdir(parents=True, exist_ok=True)
            for f in uploads_src.iterdir():
                if f.is_file():
                    shutil.copy2(f, settings.uploads_dir / f.name)
            print(f"Restored uploads to {settings.uploads_dir}")

        # Restore frags
        frags_src = tmp_path / "frags"
        if frags_src.exists():
            settings.frags_dir.mkdir(parents=True, exist_ok=True)
            for f in frags_src.iterdir():
                if f.is_file():
                    shutil.copy2(f, settings.frags_dir / f.name)
            print(f"Restored frags to {settings.frags_dir}")

    print(f"Success: Successfully restored system from {backup_file}.")


def main():
    parser = argparse.ArgumentParser(description="Masterplan Twin CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # create-admin
    p_admin = subparsers.add_parser("create-admin", help="Create an administrator account interactively")
    p_admin.add_argument("--username", required=True, help="Username for the administrator")
    p_admin.add_argument("--password", required=False, help="Password (optional, prompts securely if omitted)")
    p_admin.set_defaults(func=cmd_create_admin)

    # backup
    p_backup = subparsers.add_parser("backup", help="Online backup of SQLite DB and files")
    p_backup.add_argument("--output-dir", required=False, help="Directory to save backup archive")
    p_backup.set_defaults(func=cmd_backup)

    # restore
    p_restore = subparsers.add_parser("restore", help="Restore system from backup archive")
    p_restore.add_argument("backup_zip", help="Path to backup zip archive")
    p_restore.add_argument("--yes", "-y", action="store_true", help="Skip confirmation prompt")
    p_restore.add_argument("--force", "-f", action="store_true", help="Force restore even if database is locked")
    p_restore.set_defaults(func=cmd_restore)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
