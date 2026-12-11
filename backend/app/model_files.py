"""Platform F3 step 2: a model's IFC source and 3D fragment file in the firm's storage.

Keys follow from the project and model id, so no database change is needed:
    firms/<firm>/projects/<project>/models/<model id>/source.ifc
    firms/<firm>/projects/<project>/models/<model id>/model.frag

- **Local storage (the in-house install):** nothing changes. Files stay at the paths in `model_files` and are not
  copied a second time (uploads can be 2 GB).
- **Cloud storage (`MT_STORAGE=s3`):** after an upload / a conversion the file is also put in the store, and a server
  that does not have the file on its disk fetches it from the store into `<data>/cache/models/…` when needed.
"""
from pathlib import Path
from typing import Optional

from app.models import ModelFile

NAMES = {"ifc": "source.ifc", "frag": "model.frag"}


def model_key(db, m: ModelFile, kind: str) -> str:
    from app.storage import project_key

    return project_key(db, m.project_id, "models", str(int(m.id)), NAMES[kind])


def _recorded(m: ModelFile, kind: str) -> Optional[Path]:
    raw = m.ifc_path if kind == "ifc" else m.frag_path
    return Path(raw) if raw else None


def store_model_file(db, m: ModelFile, kind: str, local: Path) -> Optional[str]:
    """Put the file in the store when the store is not this disk. Returns the key used (None when local)."""
    from app.storage import get_storage

    store = get_storage()
    if store.is_local or not Path(local).is_file():
        return None
    key = model_key(db, m, kind)
    store.put_file(key, Path(local))
    return key


def local_model_path(db, m: ModelFile, kind: str) -> Optional[Path]:
    """A path on this disk for the model's file: the recorded one, else a cached copy fetched from the store."""
    from app.config import settings
    from app.storage import get_storage

    rec = _recorded(m, kind)
    if rec is not None and rec.is_file():
        return rec
    store = get_storage()
    if store.is_local:
        return None
    key = model_key(db, m, kind)
    cached = settings.data_dir / "cache" / key
    if cached.is_file() or store.get_file(key, cached):
        return cached
    return None


def delete_model_files(db, m: ModelFile) -> None:
    from app.config import settings
    from app.storage import get_storage

    store = get_storage()
    if store.is_local:
        return
    for kind in NAMES:
        key = model_key(db, m, kind)
        store.delete(key)
        (settings.data_dir / "cache" / key).unlink(missing_ok=True)
