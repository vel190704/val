"""I1/I3: recorded feedback, ratings and the inspectable, editable preference profile."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, col, delete, select

from studio import preferences as pf
from studio.db.models import FeedbackEvent, Render
from studio.db.session import get_session

router = APIRouter(tags=["preferences"])


class FeedbackIn(BaseModel):
    kind: str
    action: str
    data: dict = Field(default_factory=dict)
    project_id: str | None = None


@router.post("/feedback", status_code=204)
def feedback(body: FeedbackIn, s: Session = Depends(get_session)) -> None:
    """The editor reports what the creator did with a suggestion (applied / dismissed)."""
    if len(str(body.data)) > 4000:
        raise HTTPException(422, "feedback data too large")
    try:
        pf.record(s, body.kind, body.action, body.data, body.project_id)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.delete("/feedback", status_code=204)
def forget(s: Session = Depends(get_session)) -> None:
    s.exec(delete(FeedbackEvent))
    s.commit()


class RatingIn(BaseModel):
    stars: int = Field(ge=1, le=5)


@router.post("/renders/{render_id}/rating", status_code=204)
def rate(render_id: str, body: RatingIn, s: Session = Depends(get_session)) -> None:
    """Rate a finished Short; its shipped choices count for (or against) them."""
    r = s.get(Render, render_id)
    if r is None or r.status != "succeeded":
        raise HTTPException(404, "no finished render")
    final = next((e.data for e in s.exec(select(FeedbackEvent).where(
        FeedbackEvent.kind == "final")).all() if e.data.get("render_id") == render_id), {})
    for old in s.exec(select(FeedbackEvent).where(FeedbackEvent.kind == "rating")).all():
        if old.data.get("render_id") == render_id:  # re-rating replaces
            s.delete(old)
    pf.record(s, "rating", "rated", {"stars": body.stars, "render_id": render_id,
                                     "final": {k: v for k, v in final.items()
                                               if k not in ("render_id", "variant")}},
              r.project_id)


@router.get("/renders/{render_id}/rating")
def get_rating(render_id: str, s: Session = Depends(get_session)) -> dict:
    ev = next((e for e in s.exec(select(FeedbackEvent).where(FeedbackEvent.kind == "rating")
                                 .order_by(col(FeedbackEvent.created_at).desc())).all()
               if e.data.get("render_id") == render_id), None)
    return {"stars": ev.data.get("stars") if ev else None}


@router.get("/preferences")
def preferences(s: Session = Depends(get_session)) -> dict:
    evs = pf.events(s)
    ov = pf.get_overrides(s)
    return {"preferences": pf.to_dicts(pf.profile(evs, ov)), "overrides": ov,
            "events": len(evs), "recent": evs[:30]}


@router.put("/preferences/overrides")
def overrides(body: dict, s: Session = Depends(get_session)) -> dict:
    try:
        return pf.set_overrides(s, body)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
