"""J4/J5: resources, storage, cleanup of rebuildable files, and diagnostics."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlmodel import Session

from studio import diagnostics, resources
from studio.db.session import get_session

router = APIRouter(tags=["system"])


@router.get("/system")
def overview(days: int = 7, s: Session = Depends(get_session)) -> dict:
    """Machine resources, worker + queue state, job stats, engines, caches, render health."""
    return diagnostics.overview(s, max(1, min(days, 90)))


@router.get("/system/report")
def report(s: Session = Depends(get_session)) -> Response:
    """The diagnostic report as a file (secrets masked, no transcripts / chat / titles)."""
    body = json.dumps(diagnostics.report(s), indent=2, default=str)
    return Response(body, media_type="application/json", headers={
        "content-disposition": 'attachment; filename="studio-diagnostics.json"'})


@router.get("/system/storage")
def storage(s: Session = Depends(get_session)) -> dict:
    return {**resources.usage(s), "disk": resources.disk(),
            "cleanup": [{"category": k, "what": v} for k, v in resources.CATEGORIES.items()]}


@router.get("/system/cleanup/{category}")
def cleanup_plan(category: str, s: Session = Depends(get_session)) -> dict:
    """What would be deleted (nothing is deleted here)."""
    try:
        return resources.plan(s, category)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


class CleanupIn(BaseModel):
    token: str


@router.post("/system/cleanup/{category}")
def cleanup(category: str, body: CleanupIn, s: Session = Depends(get_session)) -> dict:
    try:
        return resources.apply(s, category, body.token)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
