"""After-import job resilience (2026-11-13). Found on real data: two IFCs of one building gave the same unit key, the
unit register rebuild failed, the failed step poisoned the job's session, the job could never save its status, and
after three attempts a perfectly good model was marked FAILED.

- one unit per key when two models carry the same unit;
- a failing step is rolled back and the remaining steps still run;
- a failed after-import job never marks the model failed; a failed conversion still does;
- models wrongly marked failed are repaired at start."""
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError

from app import unit_register, worker
from app.database import get_session_factory
from app.models import Job, ModelFile, Unit
from tests.test_schedules import project  # noqa: F401  (fixture)


def _unit(key, model_id, source="model-explicit", rooms=1):
    return {"unit_key": key, "key_source": source, "unit_type": "Residential", "total_area": 70.0, "internal_area": 70.0,
            "balcony_area": 0.0, "building": "B1", "storey": "L1", "source_note": "test", "model_id": model_id,
            "member_element_guids": [f"g{i}" for i in range(rooms)]}


def _models(db, pid):
    return db.query(ModelFile).filter(ModelFile.project_id == pid).order_by(ModelFile.id).all()


def test_same_unit_key_in_two_models_gives_one_unit(project, monkeypatch):  # noqa: F811
    db = get_session_factory()()
    a, b = _models(db, project["id"])[:2]
    units = [_unit("1-101", a.id, rooms=1), _unit("1-101", b.id, rooms=3), _unit("1-102", a.id, "model-inferred"),
             _unit("1-102", b.id, "model-explicit")]
    monkeypatch.setattr("app.unit_rules.compute_units", lambda db_, pid, mapping: {
        "units": units, "missing": [], "unassigned_balconies": [],
        "counts": {"model-explicit": 3, "model-inferred": 1, "rooms_total": 6, "rooms_in_units": 6}})
    res = unit_register.build_unit_register(db, project["id"])
    assert res["status"] == "success" and res["duplicate_keys"] == ["1-101", "1-102"]
    rows = {u.unit_key: u for u in db.query(Unit).filter(Unit.project_id == project["id"])}
    assert set(rows) == {"1-101", "1-102"}
    assert rows["1-101"].model_id == b.id          # more rooms wins
    assert rows["1-102"].key_source == "model-explicit" and rows["1-102"].model_id == b.id  # explicit wins
    db.close()


def test_failing_step_is_rolled_back_and_the_job_finishes(project, monkeypatch):  # noqa: F811
    db = get_session_factory()()
    m = _models(db, project["id"])[0]
    m.status = "ready"
    db.commit()

    def broken_register(db_, pid):
        db_.add(Unit(project_id=pid, unit_key="dup", key_source="model-explicit"))
        db_.add(Unit(project_id=pid, unit_key="dup", key_source="model-explicit"))
        db_.flush()  # IntegrityError: leaves the session needing a rollback

    monkeypatch.setattr("app.unit_register.build_unit_register", broken_register)
    monkeypatch.setattr("app.import_prep.queue_prepare", lambda mid: None)
    with pytest.raises(IntegrityError):
        broken_register(db, project["id"])
    db.rollback()
    worker.run_post_upload_checks_job(m.id, db)   # must not raise
    db.refresh(m)
    assert m.health_note and m.status == "ready"
    assert db.query(Unit).filter(Unit.unit_key == "dup").count() == 0
    db.close()


def test_failed_after_import_job_leaves_the_model_ready(project, monkeypatch):  # noqa: F811
    db = get_session_factory()()
    m = _models(db, project["id"])[0]
    m.status = "ready"
    db.query(Job).delete()
    db.add(Job(model_id=m.id, kind="post_upload_checks", status="queued"))
    db.commit()
    mid = m.id
    db.close()

    def boom(model_id, db_):
        db_.add(Unit(project_id=project["id"], unit_key="x", key_source="model-explicit"))
        db_.add(Unit(project_id=project["id"], unit_key="x", key_source="model-explicit"))
        db_.flush()

    monkeypatch.setattr(worker, "run_post_upload_checks_job", boom)
    assert worker.process_next_queued_job() is True
    db = get_session_factory()()
    job = db.query(Job).filter(Job.model_id == mid).one()
    assert job.status == "failed" and "IntegrityError" in job.log  # the status was saved (session rolled back first)
    assert db.get(ModelFile, mid).status == "ready"
    # a failed conversion still fails the model
    db.add(Job(model_id=mid, kind="process_ifc", status="queued"))
    db.commit()
    db.close()
    monkeypatch.setattr(worker, "process_model_job", lambda model_id, db_: (_ for _ in ()).throw(RuntimeError("bad ifc")))
    assert worker.process_next_queued_job() is True
    db = get_session_factory()()
    assert db.get(ModelFile, mid).status == "failed"
    db.close()


def test_wrongly_failed_models_are_repaired_at_start(project, tmp_path):  # noqa: F811
    db = get_session_factory()()
    good, bad = _models(db, project["id"])[:2]
    frag = tmp_path / "good.frag"
    frag.write_bytes(b"frag")
    db.query(Job).delete()
    for m, path, conv in ((good, str(frag), "completed"), (bad, str(tmp_path / "missing.frag"), "failed")):
        m.status, m.error_text, m.frag_path = "failed", "Gave up after 3 attempts", path
        db.add(Job(model_id=m.id, kind="process_ifc", status=conv))
    db.commit()
    gid, bid = good.id, bad.id
    db.close()
    assert worker.repair_false_failures() == 1
    db = get_session_factory()()
    assert db.get(ModelFile, gid).status == "ready" and db.get(ModelFile, gid).error_text is None
    assert db.get(ModelFile, bid).status == "failed"
    assert db.query(Job).filter(Job.model_id == gid, Job.kind == "post_upload_checks", Job.status == "queued").count() == 1
    assert worker.repair_false_failures() == 0
    assert Path(frag).exists()
    db.close()
