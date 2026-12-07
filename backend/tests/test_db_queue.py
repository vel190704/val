from datetime import timedelta

import pytest
from sqlalchemy import text

from studio import services
from studio.db.models import (
    AUDIO_LABEL_RE,
    Job,
    JobStatus,
    JobType,
    guess_audio_label,
    utcnow,
)
from studio.db.session import get_engine, session_scope
from studio.worker import queue


def test_sqlite_pragmas(storage):
    with get_engine().connect() as c:
        assert c.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert c.execute(text("PRAGMA foreign_keys")).scalar() == 1
        assert c.execute(text("PRAGMA busy_timeout")).scalar() == 30000
    assert (storage / "studio.db").exists()


@pytest.mark.parametrize("label", ["game", "my_mic", "voice_chat", "music", "ignore",
                                   "player:3f2a-uuid_1"])
def test_audio_label_ok(label):
    assert AUDIO_LABEL_RE.match(label)


@pytest.mark.parametrize("label", ["", "Game", "player:", "player:a b", "comms"])
def test_audio_label_bad(label):
    assert not AUDIO_LABEL_RE.match(label)


def test_guess_audio_label_from_obs_titles():
    assert guess_audio_label("Game") == "game"
    assert guess_audio_label(" Discord ") == "voice_chat"
    assert guess_audio_label("Mic/Aux") == "my_mic"
    assert guess_audio_label("Track 3") is None and guess_audio_label(None) is None


def test_foreign_keys_enforced(storage):
    from sqlalchemy.exc import IntegrityError

    from studio.db.models import MediaAsset

    with session_scope() as s:
        s.add(MediaAsset(project_id="nope", original_filename="x.mkv"))
        with pytest.raises(IntegrityError):
            s.commit()


def test_claim_is_fifo_and_exclusive(storage):
    with session_scope() as s:
        a = queue.enqueue(s, JobType.ingest, {"n": 1})
        b = queue.enqueue(s, JobType.ingest, {"n": 2})
    with session_scope() as s1, session_scope() as s2:
        j1 = queue.claim_next(s1, "w1")
        j2 = queue.claim_next(s2, "w2")
        assert (j1.id, j2.id) == (a.id, b.id)
        assert j1.status == JobStatus.running and j1.attempts == 1 and j1.worker_id == "w1"
        assert queue.claim_next(s1, "w1") is None


def test_lost_race_does_not_double_claim(storage):
    with session_scope() as s:
        job = queue.enqueue(s, JobType.ingest, {})
        assert queue.claim_next(s, "w1").id == job.id
        # a second conditional update on the same row must not match
        from sqlalchemy import update
        res = s.execute(update(Job).where(Job.id == job.id, Job.status == JobStatus.queued)
                        .values(worker_id="w2"))
        assert res.rowcount == 0


def test_fail_retries_then_fails(storage):
    with session_scope() as s:
        job = queue.enqueue(s, JobType.ingest, {}, max_attempts=2)
        queue.claim_next(s, "w")
        queue.fail(s, job.id, "boom 1")
        assert s.get(Job, job.id).status == JobStatus.queued
        queue.claim_next(s, "w")
        queue.fail(s, job.id, "boom 2")
        j = s.get(Job, job.id)
        s.refresh(j)
        assert (j.status, j.attempts, j.error) == (JobStatus.failed, 2, "boom 2")
        assert j.finished_at is not None


def test_requeue_does_not_count_attempt(storage):
    with session_scope() as s:
        job = queue.enqueue(s, JobType.ingest, {})
        queue.claim_next(s, "w")
        queue.requeue(s, job.id)
        j = s.get(Job, job.id)
        s.refresh(j)
        assert (j.status, j.attempts, j.stage) == (JobStatus.queued, 0, "interrupted")


def test_recover_orphans(storage):
    with session_scope() as s:
        fresh = queue.enqueue(s, JobType.ingest, {}, max_attempts=2)
        stale = queue.enqueue(s, JobType.ingest, {}, max_attempts=1)
        queue.claim_next(s, "dead")
        queue.claim_next(s, "dead")
        j = s.get(Job, stale.id)
        j.heartbeat_at = utcnow() - timedelta(minutes=10)
        s.add(j)
        s.commit()
        assert queue.recover_orphans(s, stale_after=timedelta(minutes=5)) == 1
        assert s.get(Job, stale.id).status == JobStatus.failed  # no attempts left
        assert s.get(Job, fresh.id).status == JobStatus.running
        assert queue.recover_orphans(s) == 1  # startup: everything running is orphaned
        assert s.get(Job, fresh.id).status == JobStatus.queued
        assert "died" in s.get(Job, fresh.id).error


def test_add_local_media_queues_ingest(storage, tmp_path):
    f = tmp_path / "my clip.mkv"
    f.write_bytes(b"x")
    with session_scope() as s:
        p = services.create_project(s, "t")
        asset, job = services.add_local_media(s, p.id, f)
        assert asset.source_mode == "reference" and asset.source_path == str(f.resolve())
        assert job.type == JobType.ingest and job.payload == {"asset_id": asset.id}
        with pytest.raises(services.NotFound):
            services.add_local_media(s, "missing-project", f)
