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


# ---------------------------------------------------------------- scratch + failure report

import pytest  # noqa: E402


def _m1(tmp_path):
    from pathlib import Path

    from studio.render.pipeline import FileResolver, load_composition

    proj = Path(__file__).parent / "fixtures" / "project_m1.json"
    return load_composition(proj), FileResolver(proj.parent, tmp_path)


@pytest.mark.ffmpeg
def test_a_failed_render_leaves_no_scratch_and_says_where_it_stopped(storage, tmp_path,
                                                                       monkeypatch):
    from studio.render import pipeline
    from studio.render.remotion_bridge import RemotionError
    from studio.worker.runner import failure_report

    def broken(props, out, work, **k):
        (work / "video.mp4").write_bytes(b"half")  # as if the renderer died midway
        raise RemotionError("remotion render failed (exit 1): Cannot allocate memory")

    monkeypatch.setattr(pipeline, "run_remotion", broken)
    c, res = _m1(tmp_path)
    work, out = tmp_path / "render", tmp_path / "out" / "r.mp4"
    with pytest.raises(RemotionError) as ei:
        pipeline.render_composition(c, out, res, work)
    assert ei.value.render_stage == "overlay"
    assert ei.value.render_encoder in ("h264_nvenc", "libx264")
    assert set(ei.value.render_timings) == {"extract", "base", "mix"}  # those that finished
    assert list(work.iterdir()) == [] and not out.exists()  # base / mix / premix / video gone
    rep = failure_report(ei.value)
    assert rep["stage"] == "overlay" and rep["kind"] == "RemotionError"
    assert "out of memory" in rep["hint"]


@pytest.mark.ffmpeg
def test_a_cancelled_render_leaves_no_scratch_and_keep_work_keeps_it(storage, tmp_path):
    from studio.render import pipeline

    class Cancel(BaseException):
        pass

    def stop_in(stage_name):
        def cb(f, st):
            if st == stage_name and f > 0:
                raise Cancel()
        return cb

    c, res = _m1(tmp_path)
    work = tmp_path / "render"  # extracts are cached under tmp_path / "work"
    with pytest.raises(Cancel) as ei:
        pipeline.render_composition(c, tmp_path / "r.mp4", res, work, on_progress=stop_in("mix"))
    assert ei.value.render_stage == "mix" and list(work.iterdir()) == []
    with pytest.raises(Cancel):  # --keep-work: the scratch is what the creator asked to keep
        pipeline.render_composition(c, tmp_path / "r.mp4", res, work, keep_work=True,
                                    on_progress=stop_in("mix"))
    assert (work / "base.mp4").exists()


def test_scratch_cleanup_touches_only_the_renders_own_files(tmp_path):
    from studio.render.pipeline import clean_scratch

    for n in ("base.mp4", "mix.wav", "premix.wav", "video.mp4", "replay_0.mp4", "ov_ab.png",
              "logo.png", "notes.txt", "my_clip.mp4"):
        (tmp_path / n).write_bytes(b"x" * 10)
    assert clean_scratch(tmp_path) == 70
    assert sorted(p.name for p in tmp_path.iterdir()) == ["my_clip.mp4", "notes.txt"]


@pytest.mark.parametrize("msg,expect", [
    ("Error: OpenEncodeSessionEx failed: out of memory (10)", "NVENC"),
    ("av_interleaved_write_frame(): No space left on device", "disk filled up"),
    ("ffmpeg exited with -9", "out of memory"),
    ("source /x.mkv changed since import", None),
])
def test_failure_hints(msg, expect):
    from studio.render.pipeline import failure_hint

    h = failure_hint(RuntimeError(msg))
    assert (h is None) if expect is None else (expect in h)


def test_tests_never_see_the_real_storage_or_an_api_key():
    """D-069A: even without the `storage` fixture (see conftest)."""
    from studio.config import REPO_ROOT, get_settings

    st = get_settings()
    real = (REPO_ROOT / "storage").resolve()
    assert real not in st.storage_dir.resolve().parents and st.storage_dir.resolve() != real
    assert str(real) not in st.db_url and str(real) not in str(st.export_path)
    assert st.anthropic_api_key.get_secret_value() == ""
