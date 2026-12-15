from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from studio.api.schemas import JobOut
from studio.db.models import Job, JobStatus
from studio.db.session import get_session
from studio.worker import queue

router = APIRouter(tags=["jobs"])


@router.get("/jobs", response_model=list[JobOut])
def list_jobs(project_id: str | None = None, status: str | None = None, limit: int = 50,
              s: Session = Depends(get_session)) -> list[JobOut]:
    q = select(Job).order_by(Job.created_at.desc()).limit(min(limit, 500))
    if project_id:
        q = q.where(Job.project_id == project_id)
    if status:
        q = q.where(Job.status == status)
    return [JobOut.of(j) for j in s.exec(q).all()]


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: str, s: Session = Depends(get_session)) -> JobOut:
    j = s.get(Job, job_id)
    if j is None:
        raise HTTPException(404, "job not found")
    return JobOut.of(j)


@router.post("/jobs/{job_id}/retry", response_model=JobOut)
def retry_job(job_id: str, s: Session = Depends(get_session)) -> JobOut:
    j = s.get(Job, job_id)
    if j is None:
        raise HTTPException(404, "job not found")
    if j.status not in (JobStatus.failed, JobStatus.cancelled):
        raise HTTPException(409, f"job is {j.status}; only failed/cancelled jobs can be retried")
    j.status, j.error, j.progress, j.stage, j.finished_at = JobStatus.queued, None, 0.0, None, None
    j.max_attempts, j.cancel_requested = j.attempts + 1, None
    s.add(j)
    queue._outputs_follow(s, j.id, JobStatus.queued)  # D-069A: the render shows queued again
    s.commit()
    return JobOut.of(j)


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
def cancel_job(job_id: str, s: Session = Depends(get_session)) -> JobOut:
    """Queued jobs are cancelled at once. A running job stops at its next progress report (its
    FFmpeg / renderer process is stopped); one that reports no progress finishes first."""
    j = s.get(Job, job_id)
    if j is None:
        raise HTTPException(404, "job not found")
    try:
        queue.request_cancel(s, j)
    except ValueError as e:
        raise HTTPException(409, f"{e}; only queued or running jobs can be cancelled") from e
    return JobOut.of(j)


class PriorityIn(BaseModel):
    priority: int = Field(ge=-20, le=20)


@router.post("/jobs/{job_id}/priority", response_model=JobOut)
def set_priority(job_id: str, body: PriorityIn, s: Session = Depends(get_session)) -> JobOut:
    """Higher runs first among queued jobs (one job runs at a time)."""
    j = s.get(Job, job_id)
    if j is None:
        raise HTTPException(404, "job not found")
    if j.status != JobStatus.queued:
        raise HTTPException(409, f"job is {j.status}; only queued jobs can be reordered")
    j.priority = body.priority
    s.add(j)
    s.commit()
    return JobOut.of(j)
