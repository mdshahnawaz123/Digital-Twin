"""Platform F3: storage behind one interface (local disk or S3-compatible), a separate prefix per firm,
key validation, and adoption of files from the old folders."""
import json

import pytest

from app.config import settings
from app.storage import LocalStorage, S3Storage, StorageError, adopt_legacy_dir, check_key, get_storage, project_key


def _exercise(store):
    store.write_json("firms/1/projects/2/tours/a.json", {"x": 1})
    store.write_bytes("firms/1/projects/2/tours/b.json", b'{"x": 2}')
    store.write_bytes("firms/2/projects/9/tours/c.json", b"{}")
    assert store.read_json("firms/1/projects/2/tours/a.json") == {"x": 1}
    assert store.read_bytes("firms/1/projects/2/tours/missing.json") is None
    assert store.list("firms/1/projects/2/tours/") == ["firms/1/projects/2/tours/a.json", "firms/1/projects/2/tours/b.json"]
    assert store.list("firms/1/") == ["firms/1/projects/2/tours/a.json", "firms/1/projects/2/tours/b.json"]
    assert store.delete("firms/1/projects/2/tours/a.json") is True
    assert store.delete("firms/1/projects/2/tours/a.json") is False
    assert store.list("firms/3/") == []


def test_local_storage(tmp_path):
    _exercise(LocalStorage(tmp_path / "store"))


def test_s3_storage_with_encryption_key():
    moto = pytest.importorskip("moto")
    import boto3

    with moto.mock_aws():
        s3 = boto3.client("s3", region_name="me-central-1")
        s3.create_bucket(Bucket="mt-test", CreateBucketConfiguration={"LocationConstraint": "me-central-1"})
        store = S3Storage("mt-test", prefix="platform", client=s3, kms_key="alias/mt-firm-1")
        _exercise(store)
        head = s3.head_object(Bucket="mt-test", Key="platform/firms/1/projects/2/tours/b.json")
        assert head["ServerSideEncryption"] == "aws:kms"
        many = [f"firms/5/projects/1/tours/{i:04d}.json" for i in range(1005)]  # > one page of listing
        for k in many:
            store.write_bytes(k, b"{}")
        assert store.list("firms/5/") == many


@pytest.mark.parametrize("bad", ["../x", "a/../../b", "/abs", "a//b", "", "a\\b", "x" * 600, "firms/1/projects/2/ x"])
def test_bad_keys_are_refused(bad, tmp_path):
    with pytest.raises(StorageError):
        check_key(bad)
    with pytest.raises(StorageError):
        LocalStorage(tmp_path).write_bytes(bad, b"")


def test_get_storage_choice(monkeypatch):
    assert isinstance(get_storage(), LocalStorage)
    monkeypatch.setenv("MT_STORAGE", "s3")
    monkeypatch.delenv("MT_S3_BUCKET", raising=False)
    with pytest.raises(StorageError):
        get_storage()


def test_tours_of_two_firms_are_stored_apart_and_old_files_are_adopted():
    from app import tours
    from app.database import get_session_factory
    from app.models import Organisation, Project

    db = get_session_factory()()
    try:
        fa, fb = Organisation(name="F3 A"), Organisation(name="F3 B")
        db.add_all([fa, fb])
        db.commit()
        pa, pb = Project(name="A", org_id=fa.id), Project(name="B", org_id=fb.id)
        db.add_all([pa, pb])
        db.commit()
        ids = (pa.id, pb.id, fa.id, fb.id)
    finally:
        db.close()
    pa_id, pb_id, fa_id, fb_id = ids
    pts = [{"x": 0, "y": 1.7, "z": 0, "yaw": 0, "pitch": 0, "t": 0}, {"x": 1, "y": 1.7, "z": 0, "yaw": 0, "pitch": 0, "t": 1}]
    ta = tours.save(pa_id, {"name": "A walk", "points": pts})
    tb = tours.save(pb_id, {"name": "B walk", "points": pts})
    assert project_key(None, pa_id, "tours").startswith(f"firms/{fa_id}/projects/{pa_id}/")
    store = get_storage()
    assert store.list(f"firms/{fa_id}/") == [f"firms/{fa_id}/projects/{pa_id}/tours/{ta['id']}.json"]
    assert store.list(f"firms/{fb_id}/") == [f"firms/{fb_id}/projects/{pb_id}/tours/{tb['id']}.json"]
    # an existing install: a tour in the old folder data/tours/<project>/ is still listed (copied once, old file kept)
    old = settings.data_dir / "tours" / str(pa_id)
    old.mkdir(parents=True)
    legacy = {"id": "f" * 32, "name": "Old walk", "points": pts, "created_at": "2026-11-01T00:00:00+00:00", "duration_s": 1}
    (old / f"{'f' * 32}.json").write_text(json.dumps(legacy), encoding="utf-8")
    assert {t["name"] for t in tours.list_tours(pa_id)} == {"A walk", "Old walk"}
    assert (old / f"{'f' * 32}.json").exists()
    assert adopt_legacy_dir(store, old, project_key(None, pa_id, "tours") + "/") == 0  # already adopted


def test_revision_snapshots_and_fix_pack_history_use_the_store():
    from app.database import get_session_factory
    from app.fix_pack import load_history, take_snapshot as fix_snapshot
    from app.models import Project
    from app.revision_report import list_snapshots, load_snapshot, take_snapshot

    db = get_session_factory()()
    try:
        p = Project(name="Rev")
        db.add(p)
        db.commit()
        s = take_snapshot(db, p.id, "test", kind="baseline")
        assert [x["id"] for x in list_snapshots(p.id)] == [s["id"]]
        assert load_snapshot(p.id, s["id"])["kind"] == "baseline"
        fix_snapshot(db, p.id, "test", issues=[])
        assert len(load_history(p.id, db)) == 1
        keys = get_storage().list("firms/")
        assert any(k.endswith(f"/projects/{p.id}/revisions/{s['id']}.json") for k in keys)
        assert any(k.endswith(f"/projects/{p.id}/fix_pack/history.json") for k in keys)
    finally:
        db.close()
