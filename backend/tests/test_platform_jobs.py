"""Platform job queue: atomic claims across several workers, heartbeats, stale-lease recovery (no write when
nothing is stale), external worker mode, and a real sample processed by app.worker_main."""
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import event

from app import worker
from app.database import get_engine, get_session_factory
from app.models import Job, ModelFile, Project
from app.sample_generator import generate_all_samples


def _model(db, ifc_path="x.ifc"):
    p = Project(name="Jobs")
    db.add(p)
    db.commit()
    m = ModelFile(project_id=p.id, name="M", filename="m.ifc", ifc_path=str(ifc_path), sha256=f"jobs-{time.time_ns()}", status="uploaded")
    db.add(m)
    db.commit()
    return m


def test_concurrent_workers_claim_each_job_exactly_once():
    db = get_session_factory()()
    try:
        m = _model(db)
        db.add_all([Job(model_id=m.id, kind="process_ifc", status="queued") for _ in range(30)])
        db.commit()
    finally:
        db.close()
    claimed, errors, lock = [], [], threading.Lock()

    def run(wid):
        s = get_session_factory()()
        try:
            while True:
                try:
                    j = worker.claim_next_job(s, f"w{wid}")
                except Exception as e:  # noqa: BLE001 - a busy database is retried, anything else is recorded
                    s.rollback()
                    if "locked" in str(e).lower():
                        time.sleep(0.01)
                        continue
                    errors.append(e)
                    return
                if j is None:
                    return
                with lock:
                    claimed.append((j.id, f"w{wid}"))
        finally:
            s.close()

    ts = [threading.Thread(target=run, args=(i,)) for i in range(6)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert not errors
    ids = [c[0] for c in claimed]
    assert len(ids) == 30 and len(set(ids)) == 30
    db = get_session_factory()()
    try:
        jobs = db.query(Job).all()
        assert all(j.status == "running" and j.attempts == 1 and j.locked_by for j in jobs)
        assert {j.locked_by for j in jobs} == {c[1] for c in claimed}
    finally:
        db.close()


def test_stale_jobs_are_requeued_or_failed_and_a_quiet_queue_sends_no_write(monkeypatch):
    monkeypatch.setenv("MT_JOB_LEASE_S", "600")
    old = datetime.utcnow() - timedelta(minutes=20)
    db = get_session_factory()()
    try:
        m = _model(db)
        fresh = Job(model_id=m.id, status="running", attempts=1, locked_by="a", heartbeat_at=datetime.utcnow(), started_at=old)
        stale = Job(model_id=m.id, status="running", attempts=1, locked_by="b", heartbeat_at=old, started_at=old)
        legacy = Job(model_id=m.id, status="running", attempts=1, started_at=old)  # from before heartbeats
        tired = Job(model_id=m.id, status="running", attempts=3, locked_by="c", heartbeat_at=old, started_at=old)
        db.add_all([fresh, stale, legacy, tired])
        db.commit()
        ids = (fresh.id, stale.id, legacy.id, tired.id)
    finally:
        db.close()
    assert worker.requeue_stale_jobs() == 3
    db = get_session_factory()()
    try:
        f, s, lg, t = (db.get(Job, i) for i in ids)
        assert f.status == "running" and s.status == "queued" and s.locked_by is None and lg.status == "queued"
        assert t.status == "failed" and "3 attempts" in t.log and db.get(ModelFile, t.model_id).status == "failed"
    finally:
        db.close()
    writes = []
    eng = get_engine()
    listener = lambda conn, cur, stmt, *a: writes.append(stmt) if stmt.lstrip().upper().startswith(("UPDATE", "INSERT", "DELETE")) else None  # noqa: E731
    event.listen(eng.__class__, "before_cursor_execute", listener)
    try:
        assert worker.requeue_stale_jobs() == 0
    finally:
        event.remove(eng.__class__, "before_cursor_execute", listener)
    assert writes == []


def test_heartbeat_moves_while_a_job_runs(monkeypatch):
    monkeypatch.setattr(worker, "HEARTBEAT_S", 0.05)
    db = get_session_factory()()
    try:
        m = _model(db)
        j = Job(model_id=m.id, status="running", locked_by="hb", heartbeat_at=datetime(2020, 1, 1))
        db.add(j)
        db.commit()
        jid = j.id
    finally:
        db.close()
    with worker._Heartbeat(jid, "hb"):
        time.sleep(0.3)
    db = get_session_factory()()
    try:
        assert db.get(Job, jid).heartbeat_at > datetime.utcnow() - timedelta(seconds=10)
    finally:
        db.close()


def test_external_mode_starts_no_worker_in_the_web_server(monkeypatch):
    import asyncio

    import app.main as m

    monkeypatch.setenv("MT_WORKER_MODE", "external")
    started = []
    monkeypatch.setattr(m, "start_background_worker", lambda: started.append(1))

    async def go():
        async with m.lifespan(m.app):
            pass

    asyncio.run(go())
    assert started == []
    monkeypatch.setenv("MT_WORKER_MODE", "inprocess")
    asyncio.run(go())
    assert started == [1]


def test_worker_main_processes_a_real_sample(tmp_path):
    from app import worker_main

    fp = Path(generate_all_samples(tmp_path / "s")["A"]["filepath"])
    db = get_session_factory()()
    try:
        m = _model(db, fp.resolve())
        db.add(Job(model_id=m.id, kind="process_ifc", status="queued"))
        db.commit()
        mid = m.id
    finally:
        db.close()
    assert worker_main.run(max_jobs=2) == 2  # the conversion, then the post-upload checks it queues
    db = get_session_factory()()
    try:
        assert db.get(ModelFile, mid).status == "ready"
        assert {(j.kind, j.status) for j in db.query(Job).filter(Job.model_id == mid)} == {("process_ifc", "completed"), ("post_upload_checks", "completed")}
    finally:
        db.close()
