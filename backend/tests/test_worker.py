import os
import shutil

import pytest
from sqlmodel import select

from studio import services
from studio.db.models import AssetStatus, AudioStream, Job, JobStatus, JobType, Render
from studio.db.session import session_scope
from studio.worker import queue
from studio.worker.runner import run_forever, run_once


def _job(job_id):
    with session_scope() as s:
        return s.get(Job, job_id)


def test_empty_queue(storage):
    assert run_once("w") is None


def test_unknown_payload_fails_with_message(storage):
    with session_scope() as s:
        job = queue.enqueue(s, JobType.ingest, {"asset_id": "does-not-exist"})
    assert run_once("w") is False
    j = _job(job.id)
    assert j.status == JobStatus.failed and "media does-not-exist" in j.error


def test_free_space_guard_fails_job(storage, monkeypatch):
    monkeypatch.setenv("STUDIO_MIN_FREE_BYTES", str(10**18))
    from studio.config import get_settings
    get_settings.cache_clear()
    with session_scope() as s:
        job = queue.enqueue(s, JobType.ingest, {"asset_id": "x"})
    assert run_once("w") is False
    assert "Not enough disk space" in _job(job.id).error


def test_render_without_composition_fails_cleanly(storage):
    with session_scope() as s:
        p = services.create_project(s, "t")
        r = Render(project_id=p.id)
        s.add(r)
        s.commit()
        job = queue.enqueue(s, JobType.render, {"render_id": r.id}, p.id)
    assert run_once("w") is False
    assert "no composition" in _job(job.id).error
    with session_scope() as s:
        assert s.get(Render, r.id).status == "failed"


@pytest.mark.ffmpeg
@pytest.mark.slow
def test_ingest_job_end_to_end(storage, fixture_path, tmp_path):
    src = tmp_path / "VALORANT clip 1.mkv"
    shutil.copyfile(fixture_path("cfr_720p30_2a.mkv"), src)
    with session_scope() as s:
        p = services.create_project(s, "first short")
        asset, job = services.add_local_media(s, p.id, src)
    run_forever(poll_s=0.01, stop_when_idle=True)

    j = _job(job.id)
    assert j.status == JobStatus.succeeded, j.error
    assert j.progress == 1.0 and j.result["audio_streams"] == 2 and j.result["is_vfr"] is False
    with session_scope() as s:
        a = services.get_asset(s, asset.id)
        assert a.status == AssetStatus.ready and a.source_status == "ok"
        assert (a.width, a.height, a.cfr_fps, a.duration_ms > 3900) == (1280, 720, 30, True)
        assert a.source_path == str(src.resolve())  # reference: absolute original
        assert not os.path.isabs(a.proxy_path)  # storage-relative
        assert services.storage_abs(a.proxy_path).exists()
        streams = s.exec(select(AudioStream).where(AudioStream.asset_id == a.id)
                         .order_by(AudioStream.stream_index)).all()
        assert [(x.stream_index, x.title, x.label) for x in streams] == [
            (1, "game", "game"), (2, "voice_chat", "voice_chat")]

        # source disappears (Windows partition unmounted) -> status 'missing'
        src.rename(tmp_path / "moved.mkv")
        assert services.refresh_source_status(s, a) == "missing"

    # extract on a missing source fails with a clear message
    with session_scope() as s:
        ej = queue.enqueue(s, JobType.extract, {"asset_id": asset.id, "in_ms": 1000,
                                                "out_ms": 2000}, asset.project_id)
    assert run_once("w") is False
    assert "mounted" in _job(ej.id).error


@pytest.mark.ffmpeg
@pytest.mark.slow
def test_extract_job(storage, fixture_path):
    with session_scope() as s:
        p = services.create_project(s, "t")
        asset, _ = services.add_local_media(s, p.id, fixture_path("vfr_720p_2a.mkv"), "copy")
    assert run_once("w") is True
    with session_scope() as s:
        a = services.get_asset(s, asset.id)
        assert a.source_mode == "copy" and not os.path.isabs(a.source_path)
        assert a.is_vfr is True
        ej = queue.enqueue(s, JobType.extract,
                           {"asset_id": a.id, "in_ms": 2500, "out_ms": 3000}, p.id)
    assert run_once("w") is True
    r = _job(ej.id).result
    assert (r["start_ms"], r["end_ms"], r["fps"]) == (500, 4021, 60)
    assert services.storage_abs(r["path"]).exists()
