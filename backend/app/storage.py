"""Platform F3: file storage behind one interface, with a separate prefix per firm.

    firms/<firm id>/projects/<project id>/<area>/<name>      e.g. firms/1/projects/4/tours/<id>.json
    firms/<firm id>/cache/<area>/<name>

Backends:
- **LocalStorage** (default): files under `<data>/store/`. The in-house install keeps working offline.
- **S3Storage** (`MT_STORAGE=s3`): any S3-compatible object store (AWS, a UAE-region provider, MinIO), bucket
  `MT_S3_BUCKET`, optional `MT_S3_ENDPOINT`, `MT_S3_PREFIX`, `MT_S3_KMS_KEY` (server-side encryption with that key).
  Credentials come from the standard AWS environment/role, never from code or logs.

Existing installs: `adopt_legacy_*` copy files from the old folders (data/tours, data/revisions, data/fix_pack,
data/cache) into the new layout the first time they are needed. The old files are left in place.
"""
from __future__ import annotations

import json
import os
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, List, Optional

_KEY_RE = re.compile(r"^[A-Za-z0-9_\-][A-Za-z0-9_.\-/]*$")


class StorageError(ValueError):
    pass


def check_key(key: str) -> str:
    if not isinstance(key, str) or not _KEY_RE.match(key) or ".." in key.split("/") or "//" in key or len(key) > 512:
        raise StorageError(f"Invalid storage key: {key!r}")
    return key


class Storage(ABC):
    @abstractmethod
    def read_bytes(self, key: str) -> Optional[bytes]: ...

    @abstractmethod
    def write_bytes(self, key: str, data: bytes) -> None: ...

    @abstractmethod
    def delete(self, key: str) -> bool: ...

    @abstractmethod
    def list(self, prefix: str) -> List[str]:
        """Keys under a prefix (prefix ends with '/'), sorted."""

    def exists(self, key: str) -> bool:
        return self.read_bytes(key) is not None

    def put_file(self, key: str, src: Path) -> None:
        """Store a (possibly large) file without reading it into memory."""
        self.write_bytes(key, Path(src).read_bytes())

    def get_file(self, key: str, dest: Path) -> bool:
        """Copy an object to a local file (atomic). False if the object does not exist."""
        data = self.read_bytes(key)
        if data is None:
            return False
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, dest)
        return True

    @property
    def is_local(self) -> bool:
        return False

    def read_json(self, key: str, default: Any = None) -> Any:
        raw = self.read_bytes(key)
        if raw is None:
            return default
        return json.loads(raw.decode("utf-8"))

    def write_json(self, key: str, value: Any) -> None:
        self.write_bytes(key, json.dumps(value).encode("utf-8"))


class LocalStorage(Storage):
    def __init__(self, root: Path):
        self.root = Path(root)

    @property
    def is_local(self) -> bool:
        return True

    def put_file(self, key: str, src: Path) -> None:
        import shutil

        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        shutil.copyfile(src, tmp)
        os.replace(tmp, p)

    def get_file(self, key: str, dest: Path) -> bool:
        import shutil

        p = self._path(key)
        if not p.is_file():
            return False
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        shutil.copyfile(p, tmp)
        os.replace(tmp, dest)
        return True

    def _path(self, key: str) -> Path:
        return self.root / check_key(key)

    def read_bytes(self, key: str) -> Optional[bytes]:
        p = self._path(key)
        return p.read_bytes() if p.is_file() else None

    def write_bytes(self, key: str, data: bytes) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, p)  # atomic on the same disk

    def delete(self, key: str) -> bool:
        p = self._path(key)
        if p.is_file():
            p.unlink()
            return True
        return False

    def list(self, prefix: str) -> List[str]:
        base = self._path(prefix.rstrip("/")) if prefix.strip("/") else self.root
        if not base.is_dir():
            return []
        return sorted(str(p.relative_to(self.root)).replace(os.sep, "/") for p in base.rglob("*")
                      if p.is_file() and not p.name.endswith(".tmp"))


class S3Storage(Storage):
    def __init__(self, bucket: str, prefix: str = "", client=None, kms_key: Optional[str] = None):
        if client is None:
            import boto3

            client = boto3.client("s3", endpoint_url=os.getenv("MT_S3_ENDPOINT") or None)
        self.s3, self.bucket, self.kms_key = client, bucket, kms_key
        self.prefix = (prefix.strip("/") + "/") if prefix.strip("/") else ""

    def _k(self, key: str) -> str:
        return self.prefix + check_key(key)

    def read_bytes(self, key: str) -> Optional[bytes]:
        try:
            return self.s3.get_object(Bucket=self.bucket, Key=self._k(key))["Body"].read()
        except self.s3.exceptions.NoSuchKey:
            return None

    def write_bytes(self, key: str, data: bytes) -> None:
        extra = {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": self.kms_key} if self.kms_key else {}
        self.s3.put_object(Bucket=self.bucket, Key=self._k(key), Body=data, **extra)

    def _extra(self) -> dict:
        return {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": self.kms_key} if self.kms_key else {}

    def put_file(self, key: str, src: Path) -> None:
        # multipart upload in chunks: large IFC files never sit in memory
        self.s3.upload_file(str(src), self.bucket, self._k(key), ExtraArgs=self._extra() or None)

    def get_file(self, key: str, dest: Path) -> bool:
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        try:
            self.s3.download_file(self.bucket, self._k(key), str(tmp))
        except Exception as e:  # botocore ClientError 404 / NoSuchKey
            if "404" in str(e) or "NoSuchKey" in str(e) or "Not Found" in str(e):
                tmp.unlink(missing_ok=True)
                return False
            raise
        os.replace(tmp, dest)
        return True

    def delete(self, key: str) -> bool:
        existed = self.read_bytes(key) is not None
        self.s3.delete_object(Bucket=self.bucket, Key=self._k(key))
        return existed

    def list(self, prefix: str) -> List[str]:
        out: List[str] = []
        token = None
        while True:
            kw = {"Bucket": self.bucket, "Prefix": self.prefix + check_key(prefix)}
            if token:
                kw["ContinuationToken"] = token
            r = self.s3.list_objects_v2(**kw)
            out += [o["Key"][len(self.prefix):] for o in r.get("Contents", [])]
            if not r.get("IsTruncated"):
                return sorted(out)
            token = r.get("NextContinuationToken")


def get_storage() -> Storage:
    from app.config import settings

    if os.getenv("MT_STORAGE", "local").strip().lower() == "s3":
        bucket = os.getenv("MT_S3_BUCKET", "").strip()
        if not bucket:
            raise StorageError("MT_STORAGE=s3 needs MT_S3_BUCKET")
        return S3Storage(bucket, os.getenv("MT_S3_PREFIX", ""), kms_key=os.getenv("MT_S3_KMS_KEY") or None)
    return LocalStorage(settings.data_dir / "store")


# ------------------------------------------------------------------ keys per firm

def _firm_of_project(db, project_id: int) -> int:
    """The firm owning a project (the default firm for projects without one). Opens a short session if needed."""
    from app.models import Project
    from app.tenancy import default_firm_id

    if db is None:
        from app.database import get_session_factory

        own = get_session_factory()()
        try:
            return _firm_of_project(own, project_id)
        finally:
            own.close()
    p = db.get(Project, project_id)
    if p is not None and p.org_id is not None:
        return p.org_id
    return default_firm_id(db)


def project_key(db, project_id: int, *parts: str) -> str:
    return check_key("/".join([f"firms/{_firm_of_project(db, project_id)}/projects/{int(project_id)}", *parts]))


def firm_cache_key(db, project_id: int, *parts: str) -> str:
    return check_key("/".join([f"firms/{_firm_of_project(db, project_id)}/cache", *parts]))


def adopt_legacy_dir(store: Storage, legacy_dir: Path, prefix: str, pattern: str = "*.json") -> int:
    """Copy files of an old local folder into the store once (files already in the store are kept). Returns count."""
    if not legacy_dir.is_dir():
        return 0
    n = 0
    have = set(store.list(prefix))
    for f in sorted(legacy_dir.glob(pattern)):
        key = prefix + f.name
        if f.is_file() and key not in have:
            store.write_bytes(key, f.read_bytes())
            n += 1
    return n


def adopt_legacy_file(store: Storage, legacy_file: Path, key: str) -> None:
    if legacy_file.is_file() and store.read_bytes(key) is None:
        store.write_bytes(key, legacy_file.read_bytes())
