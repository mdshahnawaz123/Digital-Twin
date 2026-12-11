"""Masterplan Twin - System Diagnostics and Startup Integrity Check.

Provides:
- Startup file-database integrity verification (detecting missing files or unregistered files).
- Detailed health and system metrics: disk usage, database size, worker queue, LLM usage,
  versions (Python, Node, Git SHA), and recent error logs.
"""

import os
import sys
import shutil
import logging
import subprocess
from datetime import datetime, date
from pathlib import Path
from typing import Dict, Any, List
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.config import settings
from app.models import ModelFile, Job, LLMUsage
from app.logging_config import RECENT_ERRORS

logger = logging.getLogger("masterplan")


def get_directory_size(path: Path) -> int:
    """Returns total size of all files in directory in bytes."""
    if not path.exists():
        return 0
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            fp = Path(root) / f
            try:
                total += fp.stat().st_size
            except OSError:
                pass
    return total


def perform_integrity_check(db: Session) -> Dict[str, Any]:
    """Verifies that DB model records match files on disk, and logs warnings for orphans."""
    missing_files: List[Dict[str, Any]] = []
    unregistered_files: List[Dict[str, Any]] = []

    models = db.query(ModelFile).all()
    known_ifc_paths = set()
    known_frag_names = set()

    for m in models:
        # Check IFC file
        if m.ifc_path:
            p = Path(m.ifc_path)
            known_ifc_paths.add(p.resolve())
            if not p.exists():
                missing_files.append({
                    "model_id": m.id,
                    "name": m.name,
                    "type": "ifc",
                    "expected_path": str(p),
                })
                logger.warning(f"Integrity check: DB Model {m.id} ('{m.name}') missing IFC file at {p}")

        # Check frag file if model is ready
        if m.status == "ready":
            frag_p = Path(m.frag_path) if m.frag_path else (settings.frags_dir / f"{m.id}.frag")
            if not frag_p.exists() and m.sha256 and (settings.frags_dir / f"{m.sha256}.frag").exists():
                frag_p = settings.frags_dir / f"{m.sha256}.frag"
            known_frag_names.add(frag_p.name)
            if m.sha256:
                known_frag_names.add(f"{m.sha256}.frag")
            known_frag_names.add(f"{m.id}.frag")
            if not frag_p.exists():
                missing_files.append({
                    "model_id": m.id,
                    "name": m.name,
                    "type": "frag",
                    "expected_path": str(frag_p),
                })
                logger.warning(f"Integrity check: DB Model {m.id} ('{m.name}') missing 3D frag at {frag_p}")

    # Check for unregistered files in uploads/
    if settings.uploads_dir.exists():
        for f in settings.uploads_dir.iterdir():
            if f.is_file() and f.resolve() not in known_ifc_paths:
                unregistered_files.append({
                    "type": "unregistered_upload",
                    "path": str(f),
                    "size_bytes": f.stat().st_size,
                })
                logger.warning(f"Integrity check: Unregistered upload file found: {f.name}")

    # Check for unregistered files in frags/
    if settings.frags_dir.exists():
        for f in settings.frags_dir.iterdir():
            if f.is_file() and f.name not in known_frag_names:
                unregistered_files.append({
                    "type": "unregistered_frag",
                    "path": str(f),
                    "size_bytes": f.stat().st_size,
                })
                logger.warning(f"Integrity check: Unregistered fragment file found: {f.name}")

    is_valid = len(missing_files) == 0 and len(unregistered_files) == 0
    return {
        "valid": is_valid,
        "missing_files": missing_files,
        "unregistered_files": unregistered_files,
    }


def get_git_sha() -> str:
    """Retrieves current Git commit SHA."""
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            timeout=2,
            text=True,
        )
        return out.strip()
    except Exception:
        return "unknown"


def get_node_version() -> str:
    """Retrieves Node.js version if installed."""
    try:
        out = subprocess.check_output(
            ["node", "-v"],
            stderr=subprocess.DEVNULL,
            timeout=2,
            text=True,
        )
        return out.strip()
    except Exception:
        return "not installed"


def get_system_diagnostics(db: Session) -> Dict[str, Any]:
    """Assembles comprehensive system diagnostics, disk usage, queue, and versions."""
    # 1. Database status
    db_connected = False
    try:
        db.execute(func.now())
        db_connected = True
    except Exception as e:
        logger.error(f"Diagnostics: DB connectivity check failed: {e}")

    db_size = settings.database_path.stat().st_size if settings.database_path.exists() else 0

    # 2. Disk usage
    data_dir = settings.data_dir
    try:
        usage = shutil.disk_usage(data_dir)
        total_disk = usage.total
        free_disk = usage.free
        used_disk = usage.used
    except Exception:
        total_disk, free_disk, used_disk = 0, 0, 0

    uploads_size = get_directory_size(settings.uploads_dir)
    frags_size = get_directory_size(settings.frags_dir)
    logs_size = get_directory_size(settings.logs_dir)
    backups_size = get_directory_size(data_dir / "backups")

    # 3. Worker queue status
    queue_counts = {
        "pending": db.query(Job).filter(Job.status == "pending").count(),
        "processing": db.query(Job).filter(Job.status == "processing").count(),
        "completed": db.query(Job).filter(Job.status == "completed").count(),
        "failed": db.query(Job).filter(Job.status == "failed").count(),
    }

    # 4. LLM usage today
    today_start = datetime.combine(date.today(), datetime.min.time())
    today_llm = (
        db.query(
            func.count(LLMUsage.id).label("requests"),
            func.coalesce(func.sum(LLMUsage.input_tokens), 0).label("input_tokens"),
            func.coalesce(func.sum(LLMUsage.output_tokens), 0).label("output_tokens"),
        )
        .filter(LLMUsage.created_at >= today_start)
        .first()
    )

    llm_info = {
        "requests": today_llm.requests if today_llm else 0,
        "input_tokens": int(today_llm.input_tokens) if today_llm else 0,
        "output_tokens": int(today_llm.output_tokens) if today_llm else 0,
        "estimated_cost_usd": 0.0,
    }

    # 5. Versions
    version_info = {
        "app_version": "0.1.0",
        "git_sha": get_git_sha(),
        "python_version": sys.version.split()[0],
        "node_version": get_node_version(),
    }

    # 6. Integrity check
    integrity = perform_integrity_check(db)

    # 7. Recent errors (mask local machine/user profile paths)
    import re
    recent_errors = []
    for err in list(RECENT_ERRORS):
        msg = err.get("message", "") if isinstance(err, dict) else str(err)
        msg = re.sub(r'([A-Za-z]:[\\/]Users[\\/])[^\\/]+', r'\1***', msg)
        if isinstance(err, dict):
            recent_errors.append({**err, "message": msg})
        else:
            recent_errors.append(msg)

    return {
        "database": {
            "status": "connected" if db_connected else "disconnected",
            "path": str(settings.database_path),
            "size_bytes": db_size,
        },
        "disk_usage": {
            "total_bytes": total_disk,
            "free_bytes": free_disk,
            "used_bytes": used_disk,
            "db_size_bytes": db_size,
            "uploads_size_bytes": uploads_size,
            "frags_size_bytes": frags_size,
            "logs_size_bytes": logs_size,
            "backups_size_bytes": backups_size,
        },
        "worker_queue": queue_counts,
        "llm_usage_today": llm_info,
        "version_info": version_info,
        "integrity": integrity,
        "recent_errors": recent_errors,
    }
