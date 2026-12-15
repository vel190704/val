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
    s.commit()


def requeue(s: Session, job_id: str) -> None:
    """Put an interrupted job back without counting the attempt (e.g. worker Ctrl-C)."""
    s.execute(
        update(Job).where(Job.id == job_id, Job.status == JobStatus.running)
        .values(status=JobStatus.queued, attempts=Job.attempts - 1, worker_id=None,
                stage="interrupted")
    )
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
        n += 1
    s.commit()
    return n
