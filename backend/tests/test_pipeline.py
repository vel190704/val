"""J3: the production pipeline. Jobs run through the real worker loop with stub handlers
(no media is processed); the builders (incidents, moments, proposals, variants, package) are the
real ones on an empty-evidence project."""

from __future__ import annotations

import pytest
from sqlmodel import select

from studio import pipeline
from studio.db.models import (
    AssetStatus,
    Job,
    JobStatus,
    JobType,
    MediaAsset,
    MomentRow,
    PipelineRun,
    Project,
    Render,
    utcnow,
)
from studio.worker import runner


@pytest.fixture
def s(storage):
    from studio.db.session import session_scope

    with session_scope() as sess:
        yield sess


@pytest.fixture
def stubs(monkeypatch):
    """Stub job handlers; `calls` records what ran, `fail` makes a type fail."""
    calls, fail = [], set()

    def make(t):
        def fn(ctx):
            calls.append(t)
            if t in fail:
                raise RuntimeError(f"{t} broke")
            if t == JobType.render:
                from studio.db.session import session_scope

                with session_scope() as s2:
                    r = s2.exec(select(Render).where(Render.job_id == ctx.job_id)).one()
                    r.status, r.finished_at = JobStatus.succeeded, utcnow()
                    r.report = {"validation": {"ok": True, "checks": [
                        {"name": "black_frames", "ok": False, "warning": True}]}}
                    s2.add(r)
                    s2.commit()
            return {"ok": True}
        return fn

    for t in (JobType.analyse, JobType.highlights, JobType.transcribe, JobType.render,
              JobType.ingest):
        monkeypatch.setitem(runner.HANDLERS, t, make(t))
    return calls, fail


def project(s, title="Draft", ready=True, label="voice_chat"):
    from studio.db.models import AudioStream

    p = Project(title=title, origin="watch")
    s.add(p)
    s.commit()
    a = MediaAsset(project_id=p.id, original_filename="rec.mkv",
                   status=AssetStatus.ready if ready else AssetStatus.pending,
                   duration_ms=120_000, width=1920, height=1080, fps=60.0, cfr_fps=60,
                   is_vfr=False, source_path="/x/rec.mkv")
    s.add(a)
    s.commit()
    for i, lab in enumerate(["game", label]):
        s.add(AudioStream(asset_id=a.id, stream_index=i + 1, audio_index=i, codec="aac",
                          channels=2, sample_rate=48000, label=lab))
    s.commit()
    return p, a


def drain(s, n=30):
    """Run jobs until the queue is empty, ticking the pipeline like the idle worker does."""
    from studio.db.session import session_scope

    for _ in range(n):
        if runner.run_once() is None:
            with session_scope() as s2:
                pipeline.tick(s2)
            if runner.run_once() is None:
                return
    raise AssertionError("queue never drained")


def steps(s, run_id):
    s.expire_all()
    run = s.get(PipelineRun, run_id)
    return run, {st["name"]: st for st in run.steps}


def test_a_full_run_stops_for_review_and_never_uploads(s, stubs):
    calls, _ = stubs
    p, _ = project(s)
    run = pipeline.start(s, p.id)
    drain(s)
    run, st = steps(s, run.id)
    assert st["ingest"]["status"] == "done"
    assert st["draft_edit"]["status"] == "done" and s.get(Project, p.id).composition
    assert st["analyse"]["status"] == "done" and JobType.analyse in calls
    assert st["highlights"]["status"] == "done"
    assert st["moments"]["status"] == "done"
    # default review: the clip waits for the creator
    assert run.status == "waiting" and st["clip"]["status"] == "waiting"
    pipeline.skip(s, run, "clip")
    drain(s)
    run, st = steps(s, run.id)
    assert st["transcribe"]["status"] == "done" and JobType.transcribe in calls
    assert st["proposals"]["status"] == "done" and st["variants"]["status"] == "done"
    assert run.status == "waiting" and st["render"]["status"] == "waiting"
    assert JobType.render not in calls
    pipeline.approve(s, run, "render")
    drain(s)
    run, st = steps(s, run.id)
    assert st["render"]["status"] == "done" and "black_frames" in st["render"]["summary"][-1]
    assert st["package"]["status"] == "done"
    assert st["publish"]["status"] == "handoff" and "never uploads" in st["publish"]["summary"][0]
    assert run.status == "done"
    with pytest.raises(ValueError):
        pipeline.approve(s, run, "publish")


def test_publish_and_ingest_modes_are_fixed(s):
    with pytest.raises(ValueError, match="publish|Upload"):
        pipeline.set_config(s, {"modes": {"publish": "auto"}})
    with pytest.raises(ValueError):
        pipeline.set_config(s, {"modes": {"ingest": "off"}})
    cfg = pipeline.set_config(s, {"modes": {"render": "auto", "clip": "off"}})
    assert cfg["modes"]["render"] == "auto" and cfg["modes"]["publish"] == "review"


def test_an_existing_edit_is_never_replaced(s, stubs):
    from studio import compose

    p, a = project(s)
    compose.save_composition(s, p, compose.default_composition(p, a, s, 5000, 15000))
    before = dict(s.get(Project, p.id).composition)
    s.add(MomentRow(project_id=p.id, key="k", start_ms=60_000, end_ms=70_000, title="big",
                    entertainment={"score": 80}, clip={"in_ms": 58_000, "out_ms": 72_000}))
    s.commit()
    run = pipeline.start(s, p.id, modes={"clip": "auto", "render": "off"})
    drain(s)
    run, st = steps(s, run.id)
    assert st["draft_edit"]["status"] == "skipped"
    assert st["clip"]["status"] == "skipped" and "untouched draft" in st["clip"]["summary"][0]
    s.expire_all()
    assert s.get(Project, p.id).composition["clip"] == before["clip"]


def test_the_clip_moves_to_the_best_moment_on_the_pipelines_own_draft(s, stubs, monkeypatch):
    from studio import versions
    from studio.api import analysis

    p, _ = project(s)

    def fake_build(project_id, s):  # the real build would replace the rows we insert
        return analysis.MomentsOut(moments=[], notes=[], stale=False)
    monkeypatch.setattr(analysis, "build_moments", fake_build)
    for key, score, a in (("a", 30, 10_000), ("b", 85, 60_000)):
        s.add(MomentRow(project_id=p.id, key=key, start_ms=a, end_ms=a + 8000, title=key,
                        entertainment={"score": score},
                        clip={"in_ms": a - 2000, "out_ms": a + 10_000}))
    s.commit()
    run = pipeline.start(s, p.id, modes={"clip": "auto", "render": "off"})
    drain(s)
    run, st = steps(s, run.id)
    assert st["clip"]["status"] == "done" and "“b”" in st["clip"]["summary"][0]
    s.expire_all()
    clip = s.get(Project, p.id).composition["clip"]
    assert (clip["in_ms"], clip["out_ms"]) == (58_000, 70_000)
    assert any(v.label == "before pipeline clip" for v in versions.list_versions(s, p.id))


def test_optional_failures_continue_required_ones_stop_and_retry(s, stubs):
    _, fail = stubs
    fail.add(JobType.analyse)
    p, _ = project(s)
    run = pipeline.start(s, p.id, modes={"clip": "off", "render": "off"})
    drain(s)
    run, st = steps(s, run.id)
    assert st["analyse"]["status"] == "failed" and "analyse broke" in st["analyse"]["error"]
    assert run.status == "done"  # optional: the rest went on
    # a required step failing stops the run
    fail.add(JobType.ingest)
    p2, _ = project(s, ready=False)
    from studio import services

    services.queue_ingest(s, s.exec(select(MediaAsset).where(
        MediaAsset.project_id == p2.id)).one())
    run2 = pipeline.start(s, p2.id)
    drain(s)
    run2, st2 = steps(s, run2.id)
    assert run2.status == "failed" and st2["ingest"]["status"] == "failed"
    assert st2["draft_edit"]["status"] == "pending"
    # fixed → retry carries on
    fail.discard(JobType.ingest)
    a = s.exec(select(MediaAsset).where(MediaAsset.project_id == p2.id)).one()
    a.status = AssetStatus.ready
    s.add(a)
    s.commit()
    pipeline.retry(s, run2, "ingest")
    drain(s)
    run2, st2 = steps(s, run2.id)
    assert st2["ingest"]["status"] == "done" and st2["draft_edit"]["status"] == "done"


def test_no_labelled_comms_skips_captions(s, stubs):
    p, _ = project(s, label="game")
    run = pipeline.start(s, p.id, modes={"clip": "off", "render": "off"})
    drain(s)
    _, st = steps(s, run.id)
    assert st["transcribe"]["status"] == "skipped" and "labelled" in st["transcribe"]["summary"][0]


def test_pipeline_jobs_yield_to_manual_ones(s):
    from studio.worker import queue

    p, a = project(s)
    auto = queue.enqueue(s, JobType.analyse, {"media_id": a.id}, p.id,
                         priority=pipeline.PRIORITY)
    manual = queue.enqueue(s, JobType.highlights, {"media_id": a.id}, p.id)
    chat = queue.enqueue(s, JobType.assist, {}, p.id)
    order = [queue.claim_next(s, "w").id for _ in range(3)]
    assert order == [chat.id, manual.id, auto.id]


def test_one_active_run_per_project_and_cancel(s, stubs):
    p, _ = project(s)
    run = pipeline.start(s, p.id)
    assert pipeline.start(s, p.id).id == run.id
    queued = [j for j in s.exec(select(Job).where(Job.project_id == p.id)).all()
              if j.status == JobStatus.queued]
    assert queued
    pipeline.cancel(s, run)
    s.expire_all()
    assert s.get(PipelineRun, run.id).status == "cancelled"
    assert all(s.get(Job, j.id).status == JobStatus.cancelled for j in queued)


def test_watched_imports_start_a_run_only_when_enabled(s):
    p, _ = project(s)
    pipeline.on_imported(s, p.id)
    assert pipeline.active_run(s, p.id) is None
    pipeline.set_config(s, {"on_watch": True})
    pipeline.on_imported(s, p.id)
    assert pipeline.active_run(s, p.id).trigger == "watch"


def test_api(storage, stubs):
    from fastapi.testclient import TestClient

    from studio.api.main import create_app
    from studio.db.session import session_scope

    with session_scope() as s2:
        pid = project(s2)[0].id
    with TestClient(create_app()) as c:
        cfg = c.get("/api/pipeline").json()
        assert [x["name"] for x in cfg["steps"]][-1] == "publish"
        assert c.put("/api/pipeline", json={"modes": {"publish": "auto"}}).status_code == 422
        assert c.get(f"/api/projects/{pid}/pipeline").json() is None
        run = c.post(f"/api/projects/{pid}/pipeline", json={"modes": {"clip": "review"}}).json()
        with session_scope() as s2:
            drain(s2)
        run = c.get(f"/api/projects/{pid}/pipeline").json()
        assert run["status"] == "waiting"
        r = c.post(f"/api/pipeline/runs/{run['id']}/steps/clip/skip")
        assert r.status_code == 200
        assert c.post(f"/api/pipeline/runs/{run['id']}/steps/clip/nope").status_code == 404
        assert c.post(f"/api/pipeline/runs/{run['id']}/cancel").status_code == 200
        assert c.get("/api/pipeline/runs").json()[0]["status"] == "cancelled"
