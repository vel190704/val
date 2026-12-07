from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from studio.api.schemas import JobOut
from studio.db.models import Job, JobStatus
from studio.db.session import get_session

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
    j.max_attempts = j.attempts + 1
    s.add(j)
    s.commit()
    return JobOut.of(j)


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
def cancel_job(job_id: str, s: Session = Depends(get_session)) -> JobOut:
    """Cancels queued jobs. Running jobs can't be interrupted yet (single worker, M0)."""
    j = s.get(Job, job_id)
    if j is None:
        raise HTTPException(404, "job not found")
    if j.status != JobStatus.queued:
        raise HTTPException(409, f"job is {j.status}; only queued jobs can be cancelled")
    j.status = JobStatus.cancelled
    s.add(j)
    s.commit()
    return JobOut.of(j)
