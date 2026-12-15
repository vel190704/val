"""DB-backed job queue: enqueue, atomic claim, progress/heartbeat, finish/fail, orphan recovery.

Claim is a conditional UPDATE (`WHERE id=? AND status='queued'`) checked via rowcount, which is
atomic on SQLite and Postgres alike. One worker runs one job at a time.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, update
from sqlmodel import Session, select

from studio.db.models import Job, JobStatus, JobType, utcnow

# J4: the creator is waiting on these; everything else is FIFO at 0, pipeline work below
DEFAULT_PRIORITY = {JobType.assist: 10}


def enqueue(
    s: Session, type: JobType, payload: dict, project_id: str | None = None,
    max_attempts: int = 1, priority: int | None = None,
) -> Job:
    job = Job(type=type, payload=payload, project_id=project_id, max_attempts=max_attempts,
              priority=DEFAULT_PRIORITY.get(type, 0) if priority is None else priority)
    s.add(job)
    s.commit()
    s.refresh(job)
    return job


def claim_next(s: Session, worker_id: str) -> Job | None:
    for _ in range(5):  # lost a race -> try the next candidate
        cand = s.exec(
            select(Job.id).where(Job.status == JobStatus.queued)
            .order_by(func.coalesce(Job.priority, 0).desc(), Job.created_at, Job.id).limit(1)
        ).first()
        if cand is None:
            return None
        now = utcnow()
        res = s.execute(
            update(Job)
            .where(Job.id == cand, Job.status == JobStatus.queued)
            .values(status=JobStatus.running, worker_id=worker_id, started_at=now,
                    heartbeat_at=now, attempts=Job.attempts + 1, progress=0.0,
                    stage=None, error=None)
        )
        s.commit()
        if res.rowcount == 1:
            job = s.get(Job, cand)
            s.refresh(job)
            return job
    return None


def set_progress(s: Session, job_id: str, progress: float, stage: str | None) -> None:
    s.execute(
        update(Job).where(Job.id == job_id)
        .values(progress=round(progress, 4), stage=stage, heartbeat_at=utcnow())
    )
    s.commit()


def finish(s: Session, job_id: str, result: dict | None) -> None:
    s.execute(
        update(Job).where(Job.id == job_id)
        .values(status=JobStatus.succeeded, result=result, progress=1.0, stage="done",
                finished_at=utcnow(), heartbeat_at=utcnow())
    )
    s.commit()


def fail(s: Session, job_id: str, error: str) -> None:
    """Retry if attempts remain, else mark failed."""
    job = s.get(Job, job_id)
    s.refresh(job)
    retry = job.attempts < job.max_attempts
    job.status = JobStatus.queued if retry else JobStatus.failed
    job.error = error[-8000:]
    job.finished_at = None if retry else utcnow()
    s.add(job)
    _outputs_follow(s, job_id, JobStatus.queued if retry else JobStatus.failed, error)
    s.commit()


def requeue(s: Session, job_id: str) -> None:
    """Put an interrupted job back without counting the attempt (e.g. worker Ctrl-C)."""
    s.execute(
        update(Job).where(Job.id == job_id, Job.status == JobStatus.running)
        .values(status=JobStatus.queued, attempts=Job.attempts - 1, worker_id=None,
                stage="interrupted")
    )
    _outputs_follow(s, job_id, JobStatus.queued)
    s.commit()


def recover_orphans(s: Session, stale_after: timedelta | None = None) -> int:
    """Jobs left `running` by a dead worker. With a single worker, call with stale_after=None at
    startup to recover all of them; otherwise only those whose heartbeat is older."""
    q = select(Job).where(Job.status == JobStatus.running)
    if stale_after is not None:
        q = q.where(Job.heartbeat_at < utcnow() - stale_after)
    n = 0
    for job in s.exec(q).all():
        if job.attempts < job.max_attempts:
            job.status = JobStatus.queued
        else:
            job.status = JobStatus.failed
            job.finished_at = utcnow()
        job.error = f"worker {job.worker_id} died while running this job"
        s.add(job)
        _outputs_follow(s, job.id, job.status, job.error, stage="interrupted")
        n += 1
    s.commit()
    return n


def _outputs_follow(s: Session, job_id: str, status: JobStatus, error: str | None = None,
                    stage: str | None = None) -> None:
    """D-069A: what a job was making (a render, an export) follows the job when something
    other than its handler ends or restarts it: a failure before the handler ran, a dead worker,
    Ctrl-C, a retry. Finished rows (succeeded / cancelled) are never touched; a failure the
    handler already recorded keeps its report."""
    from studio.db.models import Export, Render

    for model in (Render, Export):
        live = [JobStatus.queued, JobStatus.running]
        if status == JobStatus.queued:
            live.append(JobStatus.failed)  # a retry
        for row in s.exec(select(model).where(model.job_id == job_id,
                                              model.status.in_(live))).all():
            if row.status == status:
                continue
            if status == JobStatus.failed:
                row.finished_at = utcnow()
                if not (row.report or {}).get("error"):
                    row.report = {**(row.report or {}), "error": (error or "failed")[-4000:],
                                  **({"stage": stage} if stage else {})}
            else:
                row.finished_at = None
            row.status = status
            s.add(row)


def cancel_requested(s: Session, job_id: str) -> bool:
    return bool(s.exec(select(Job.cancel_requested).where(Job.id == job_id)).first())


def request_cancel(s: Session, job: Job) -> Job:
    """J4: queued → cancelled now; running → flagged, stops at its next progress report."""
    if job.status == JobStatus.queued:
        job.status, job.finished_at = JobStatus.cancelled, utcnow()
        _cancel_outputs(s, job.id)
    elif job.status == JobStatus.running:
        job.cancel_requested = True
    else:
        raise ValueError(f"job is {job.status}")
    s.add(job)
    s.commit()
    return job


def mark_cancelled(s: Session, job_id: str) -> None:
    s.execute(update(Job).where(Job.id == job_id).values(
        status=JobStatus.cancelled, finished_at=utcnow(), stage="cancelled",
        error="cancelled by you while running"))
    _cancel_outputs(s, job_id)
    s.commit()


def _cancel_outputs(s: Session, job_id: str) -> None:
    """What a cancelled job was making shows as cancelled, not stuck in queued / running."""
    from studio.db.models import AssetStatus, Export, MediaAsset, Render, YoutubeUpload

    for model in (Render, Export):
        s.execute(update(model).where(model.job_id == job_id,
                                      model.status.in_([JobStatus.queued, JobStatus.running]))
                  .values(status=JobStatus.cancelled, finished_at=utcnow()))
    # a started upload keeps its session and shows as failed, so H2's Retry resumes it; one
    # that never started is cancelled and gives its quota back
    s.execute(update(YoutubeUpload).where(YoutubeUpload.job_id == job_id,
                                          YoutubeUpload.status == "uploading")
              .values(status="failed", error="cancelled by you while uploading",
                      finished_at=utcnow()))
    s.execute(update(YoutubeUpload).where(YoutubeUpload.job_id == job_id,
                                          YoutubeUpload.status == "queued")
              .values(status="cancelled", quota_units=0, finished_at=utcnow()))
    job = s.get(Job, job_id)
    if job is not None and job.type == JobType.ingest:
        a = s.get(MediaAsset, (job.payload or {}).get("asset_id"))
        if a is not None and a.status in (AssetStatus.pending, AssetStatus.ingesting):
            a.status, a.error = AssetStatus.error, "ingest cancelled: retry its job"
            s.add(a)
