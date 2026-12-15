"""D-069A: a render's / export's row follows its job whatever ends the job (crash, a failure
before the handler runs, retry, Ctrl-C), and a failed or cancelled render leaves no scratch."""

from studio import services
from studio.db.models import Export, Job, JobStatus, JobType, Render
from studio.db.session import session_scope
from studio.worker import queue
from studio.worker.runner import run_once


def _render_job(s):
    p = services.create_project(s, "t")
    r = Render(project_id=p.id)
    s.add(r)
    s.commit()
    job = queue.enqueue(s, JobType.render, {"render_id": r.id}, p.id)
    r.job_id = job.id
    s.add(r)
    s.commit()
    return p, r, job


def test_a_crashed_workers_render_shows_failed_not_running(storage):
    with session_scope() as s:
        _, r, job = _render_job(s)
        queue.claim_next(s, "dead-worker")
        r = s.get(Render, r.id)
        r.status = JobStatus.running  # the handler had started
        s.add(r)
        s.commit()
        assert queue.recover_orphans(s) == 1  # the next worker starts
        s.expire_all()
        assert s.get(Job, job.id).status == JobStatus.failed
        r = s.get(Render, r.id)
        assert r.status == JobStatus.failed and r.finished_at is not None
        assert "worker" in r.report["error"] and r.report["stage"] == "interrupted"


def test_a_failure_before_the_handler_runs_fails_the_render(storage, monkeypatch):
    from studio.worker import runner

    def full(*a, **k):
        raise RuntimeError("only 1.2 GB free on the storage disk; 2.0 GB needed")

    monkeypatch.setattr(runner, "ensure_free_space", full)
    with session_scope() as s:
        _, r, _ = _render_job(s)
    assert run_once("w") is False
    with session_scope() as s:
        r = s.get(Render, r.id)
        assert r.status == JobStatus.failed
        assert "GB free" in r.report["error"]


def test_retry_and_requeue_put_the_render_back_in_the_queue(storage):
    from fastapi.testclient import TestClient

    from studio.api.main import create_app

    with session_scope() as s:
        _, r, job = _render_job(s)
        queue.claim_next(s, "w")
        queue.fail(s, job.id, "boom")
        rr = s.get(Render, r.id)
        rr.status, rr.report = JobStatus.failed, {"error": "boom"}
        s.add(rr)
        s.commit()
    with TestClient(create_app()) as c:
        assert c.post(f"/api/jobs/{job.id}/retry").status_code == 200
    with session_scope() as s:
        rr = s.get(Render, r.id)
        assert rr.status == JobStatus.queued and rr.finished_at is None
        queue.claim_next(s, "w")
        rr.status = JobStatus.running
        s.add(rr)
        s.commit()
        queue.requeue(s, job.id)  # Ctrl-C on the worker
        s.expire_all()
        assert s.get(Render, r.id).status == JobStatus.queued


def test_an_export_that_fails_before_starting_is_failed(storage):
    with session_scope() as s:
        p, r, _ = _render_job(s)
        e = Export(project_id=p.id, render_id=r.id)
        s.add(e)
        s.commit()
        job = queue.enqueue(s, JobType.export, {"export_id": e.id}, p.id)
        e.job_id = job.id
        s.add(e)
        s.commit()
        queue.claim_next(s, "w")  # the render job: leave it running
        j = queue.claim_next(s, "w")
        assert j.id == job.id
    from studio.worker.runner import run_job

    assert run_job(j) is False  # its render never finished
    with session_scope() as s:
        e = s.get(Export, e.id)
        assert e.status == JobStatus.failed and "re-render" in (e.report or {}).get("error", "")
