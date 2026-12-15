"""J4/J5: resources, cleanup of rebuildable files, running-job cancellation, priorities,
diagnostics and redaction."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from studio import diagnostics, resources
from studio.db.models import AppSetting, Job, JobStatus, JobType, Project, Render


@pytest.fixture
def s(storage):
    from studio.db.session import session_scope

    with session_scope() as sess:
        yield sess


# ---------------------------------------------------------------- measuring


def test_parse_nvidia_smi_and_meminfo():
    g = resources.parse_nvidia_smi("NVIDIA GeForce RTX 4060 Laptop GPU, 1234, 8188, 37, 61\n"
                                   "garbage line\n")
    assert g == [{"name": "NVIDIA GeForce RTX 4060 Laptop GPU", "memory_used_mb": 1234,
                  "memory_total_mb": 8188, "utilization_pct": 37, "temperature_c": 61}]
    m = resources._meminfo("MemTotal:       16000000 kB\nMemAvailable:    4000000 kB\n")
    assert m["MemTotal"] == 16000000 * 1024 and m["MemAvailable"] == 4000000 * 1024


def test_snapshot_never_invents_numbers(storage, monkeypatch):
    monkeypatch.setattr(resources.shutil, "which", lambda _x: None)
    snap = resources.snapshot()
    assert snap["gpu"]["known"] is False and "nvidia-smi" in snap["gpu"]["note"]
    assert snap["disk"]["storage"]["free_bytes"] > 0
    assert snap["cpu"]["cores"]


# ---------------------------------------------------------------- cleanup


def _file(p, n=1000):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * n)
    return p


def test_cleanup_only_offers_rebuildable_files(s, storage):
    p = Project(title="a")
    busy = Project(title="busy")
    s.add(p)
    s.add(busy)
    s.commit()
    root = storage
    work = _file(root / "projects" / p.id / "work" / "src.0-1000.mkv", 5000)
    proxy = _file(root / "projects" / p.id / "proxy" / "src.mp4", 3000)
    render = _file(root / "projects" / p.id / "renders" / "r.mp4", 3000)
    busy_work = _file(root / "projects" / busy.id / "work" / "x.mkv")
    orphan = _file(root / "projects" / "gone-project" / "proxy" / "x.mp4", 700)
    s.add(Job(type=JobType.render, project_id=busy.id))
    s.commit()

    plan = resources.plan(s, "work")
    assert [i["path"] for i in plan["items"]] == [f"projects/{p.id}/work"]
    assert plan["bytes"] == 5000 and "queued or running" in plan["skipped"][0]
    with pytest.raises(ValueError, match="changed"):
        resources.apply(s, "work", "not-the-token")
    out = resources.apply(s, "work", plan["token"])
    assert out["freed_bytes"] == 5000
    assert not work.exists() and work.parent.is_dir()  # emptied, folder kept
    assert proxy.exists() and render.exists() and busy_work.exists()

    o = resources.plan(s, "orphans")
    assert [i["path"] for i in o["items"]] == ["projects/gone-project"]
    resources.apply(s, "orphans", o["token"])
    assert not orphan.exists() and proxy.exists()
    with pytest.raises(ValueError):
        resources.plan(s, "renders")


def test_usage_by_kind(s, storage):
    _file(storage / "projects" / "p1" / "proxy" / "a.mp4", 2000)
    _file(storage / "projects" / "p1" / "work" / "b.mkv", 1000)
    u = resources.usage(s)
    assert u["by_kind"]["proxy"] == 2000 and u["by_kind"]["work"] == 1000
    assert u["projects"][0]["bytes"] == 3000


# ---------------------------------------------------------------- jobs: cancel + priority


def test_a_running_job_stops_at_its_next_progress_report(s, monkeypatch):
    from studio import services
    from studio.db.session import session_scope
    from studio.worker import queue, runner

    p = Project(title="p")
    s.add(p)
    s.commit()
    seen = []

    def slow(ctx):
        ctx.progress(0.1, "working")
        with session_scope() as s2:  # the creator clicks Cancel meanwhile
            queue.request_cancel(s2, s2.get(Job, ctx.job_id))
        seen.append("before")
        ctx.progress(1.0, "done")
        seen.append("after")  # never reached
        return {}

    monkeypatch.setitem(runner.HANDLERS, JobType.render, slow)
    from studio import compose

    monkeypatch.setattr(compose, "get_composition", lambda _p: object())
    r, job = services.queue_render(s, p.id)
    assert runner.run_once() is False
    s.expire_all()
    j = s.get(Job, job.id)
    assert j.status == JobStatus.cancelled and "cancelled" in j.error
    assert s.get(Render, r.id).status == JobStatus.cancelled
    assert seen == ["before"]


def test_cancel_queued_and_priorities_via_api(storage):
    from fastapi.testclient import TestClient

    from studio.api.main import create_app
    from studio.db.session import session_scope
    from studio.worker import queue

    with session_scope() as s2:
        a = queue.enqueue(s2, JobType.analyse, {})
        b = queue.enqueue(s2, JobType.analyse, {})
        done = queue.enqueue(s2, JobType.analyse, {})
        done.status = JobStatus.succeeded
        s2.add(done)
        s2.commit()
        ids = a.id, b.id, done.id
    with TestClient(create_app()) as c:
        r = c.post(f"/api/jobs/{ids[1]}/priority", json={"priority": 5}).json()
        assert r["priority"] == 5
        assert c.post(f"/api/jobs/{ids[1]}/priority", json={"priority": 99}).status_code == 422
        with session_scope() as s2:
            assert queue.claim_next(s2, "w").id == ids[1]
        # b is running now: cancel flags it; a is queued: cancelled at once
        r = c.post(f"/api/jobs/{ids[1]}/cancel").json()
        assert r["status"] == "running" and r["cancel_requested"] is True
        assert c.post(f"/api/jobs/{ids[0]}/cancel").json()["status"] == "cancelled"
        assert c.post(f"/api/jobs/{ids[2]}/cancel").status_code == 409
        r = c.post(f"/api/jobs/{ids[0]}/retry").json()
        assert r["status"] == "queued" and r["cancel_requested"] is False


# ---------------------------------------------------------------- diagnostics


def test_redact_masks_secrets_and_private_paths(storage):
    from pathlib import Path

    from studio.config import get_settings

    home = str(Path.home())
    txt = ("Authorization: Bearer abcdefghijk12345 token=ya29.A0xyz "
           "refresh_token=1//0gabcdefghijk "
           f"key sk-ant-api03-zzz mail me@example.com failed on /mnt/win/Videos/OBS/2026-12-14.mkv "
           f"and {home}/notes.txt and {get_settings().storage_dir}/projects/p/work/x.mkv "
           "via https://www.googleapis.com/upload/youtube/v3/videos")
    out = diagnostics.redact(txt, 2000)
    for secret in ("abcdefghijk12345", "ya29.A0xyz", "1//0gabcdefghijk", "sk-ant-api03",
                   "me@example.com", "/mnt/win/Videos"):
        assert secret not in out
    assert "…/2026-12-14.mkv" in out and "<storage>/projects/p/work/x.mkv" in out
    assert "https://www.googleapis.com/upload/youtube/v3/videos" in out


def test_job_stats():
    t0 = datetime(2026, 12, 15, tzinfo=UTC)

    def j(t, status, secs=10, err=None):
        return {"type": t, "status": status, "started_at": t0,
                "finished_at": t0 + timedelta(seconds=secs), "error": err}
    stats = {x["type"]: x for x in diagnostics.job_stats([
        j("render", JobStatus.succeeded, 60), j("render", JobStatus.succeeded, 100),
        j("render", JobStatus.failed, err="RemotionError: boom at /home/u/clip.mkv\nmore"),
        j("render", JobStatus.cancelled), j("ingest", JobStatus.succeeded, 5)])}
    r = stats["render"]
    assert r["total"] == 4 and r["failure_rate"] == round(1 / 3, 2)
    assert r["median_s"] == 80 and r["p95_s"] == 100
    assert r["last_failure"].startswith("RemotionError: boom")
    assert "/home/u" not in r["last_failure"]
    assert stats["ingest"]["failure_rate"] == 0


def test_worker_state(s):
    now = datetime(2026, 12, 15, 12, tzinfo=UTC)
    st = diagnostics.worker_state(s, now)
    assert st["alive"] is False and "no worker" in st["notes"][0]
    recent = (now - timedelta(seconds=5)).isoformat()
    s.add(AppSetting(key="worker", value={"id": "a", "state": "idle", "at": recent,
                                          "seen": {"a": recent, "b": recent}}))
    s.commit()
    st = diagnostics.worker_state(s, now)
    assert st["alive"] and st["workers_recent"] == 2 and "GPU" in st["notes"][0]


def test_render_health(s):
    p = Project(title="p")
    s.add(p)
    s.commit()
    for status, checks in ((JobStatus.succeeded, [{"name": "freeze", "ok": False,
                                                   "warning": True}]),
                           (JobStatus.succeeded, []), (JobStatus.failed, [])):
        s.add(Render(project_id=p.id, status=status,
                     report={"validation": {"ok": True, "checks": checks}}))
    s.commit()
    h = diagnostics.render_health(s)
    assert h["counts"] == {"succeeded": 2, "failed": 1} and h["qa_warnings"] == {"freeze": 1}
    assert h["failure_rate"] == round(1 / 3, 2)


def test_overview_and_report_api_without_secrets(storage, monkeypatch):
    from fastapi.testclient import TestClient

    from studio.api.main import create_app
    from studio.config import get_settings
    from studio.db.session import session_scope
    from studio.worker import queue

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-supersecret")
    monkeypatch.setenv("STUDIO_FORCE_ENCODER", "libx264")
    get_settings.cache_clear()
    with session_scope() as s2:
        j = queue.enqueue(s2, JobType.analyse, {})
        queue.fail(s2, j.id, "boom: token=abc123secret")
    with TestClient(create_app()) as c:
        o = c.get("/api/system").json()
        assert {"resources", "worker", "queue", "jobs", "providers", "caches",
                "renders"} <= set(o)
        assert any(p["name"].startswith("visual gameplay") and not p["ok"]
                   for p in o["providers"])
        r = c.get("/api/system/report")
        assert r.headers["content-disposition"].startswith("attachment")
        body = r.text
        assert "supersecret" not in body and "abc123secret" not in body
        assert '"anthropic_api_key_set": true' in body
        plan = c.get("/api/system/cleanup/work").json()
        assert plan["items"] == [] and plan["token"]
        assert c.get("/api/system/cleanup/renders").status_code == 404
        assert c.post("/api/system/cleanup/work", json={"token": "x"}).status_code == 409
        assert "cleanup" in c.get("/api/system/storage").json()
