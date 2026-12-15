"""J3: the production pipeline (studio/pipeline.py): settings, runs per project, and the
creator's controls (approve / skip / retry a step, cancel a run)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, col, select

from studio import pipeline, services
from studio.db.models import PipelineRun
from studio.db.session import get_session

router = APIRouter(tags=["pipeline"])


@router.get("/pipeline")
def get_config(s: Session = Depends(get_session)) -> dict:
    return pipeline.get_config(s)


@router.put("/pipeline")
def put_config(body: dict, s: Session = Depends(get_session)) -> dict:
    try:
        return pipeline.set_config(s, body)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


class StartIn(BaseModel):
    modes: dict[str, str] | None = None  # this run only


@router.post("/projects/{project_id}/pipeline", status_code=201)
def start(project_id: str, body: StartIn | None = None,
          s: Session = Depends(get_session)) -> dict:
    """Start a run (or get the one already going)."""
    services.get_project(s, project_id)
    return pipeline.run_out(pipeline.start(s, project_id, modes=body.modes if body else None))


@router.get("/projects/{project_id}/pipeline")
def latest(project_id: str, s: Session = Depends(get_session)) -> dict | None:
    services.get_project(s, project_id)
    run = s.exec(select(PipelineRun).where(PipelineRun.project_id == project_id)
                 .order_by(col(PipelineRun.created_at).desc())).first()
    return pipeline.run_out(run) if run else None


@router.get("/pipeline/runs")
def runs(status: str | None = None, limit: int = 50,
         s: Session = Depends(get_session)) -> list[dict]:
    q = select(PipelineRun).order_by(col(PipelineRun.created_at).desc()).limit(min(limit, 200))
    if status:
        q = q.where(PipelineRun.status == status)
    return [pipeline.run_out(r) for r in s.exec(q).all()]


def _run(s: Session, run_id: str) -> PipelineRun:
    r = s.get(PipelineRun, run_id)
    if r is None:
        raise HTTPException(404, "run not found")
    return r


@router.post("/pipeline/runs/{run_id}/steps/{step}/{action}")
def step_action(run_id: str, step: str, action: str, s: Session = Depends(get_session)) -> dict:
    run = _run(s, run_id)
    fn = {"approve": pipeline.approve, "skip": pipeline.skip, "retry": pipeline.retry}.get(action)
    if fn is None:
        raise HTTPException(404, "action must be approve, skip or retry")
    if run.status in ("cancelled",) or (run.status == "done" and action != "retry"):
        raise HTTPException(409, f"the run is {run.status}")
    try:
        fn(s, run, step)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    s.expire_all()
    return pipeline.run_out(_run(s, run_id))


@router.post("/pipeline/runs/{run_id}/cancel")
def cancel(run_id: str, s: Session = Depends(get_session)) -> dict:
    run = _run(s, run_id)
    if run.status not in pipeline.ACTIVE:
        raise HTTPException(409, f"the run is {run.status}")
    pipeline.cancel(s, run)
    s.expire_all()
    return pipeline.run_out(_run(s, run_id))
