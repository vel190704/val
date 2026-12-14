"""Version history (phase D): snapshots of project.json kept in the DB.

- automatic: when a save comes in and the newest snapshot is older than AUTO_EVERY, the state
  *before* that save is kept ("autosave"); the newest AUTO_KEEP automatic ones are kept;
- before big changes (AI edit, preset, brand kit, restore): the state before, labelled;
- named: the creator's "save version", never pruned.
Snapshots are whole documents (a few KB); restoring validates them against the current media.
"""

from __future__ import annotations

from datetime import timedelta

from sqlmodel import Session, col, select

from studio.db.models import CompositionVersion, Project, utcnow

AUTO_EVERY = timedelta(minutes=5)
AUTO_KEEP = 30


def _aware(dt):  # SQLite returns naive datetimes
    from datetime import UTC

    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def latest(s: Session, project_id: str) -> CompositionVersion | None:
    return s.exec(select(CompositionVersion).where(CompositionVersion.project_id == project_id)
                  .order_by(col(CompositionVersion.created_at).desc())).first()


def snapshot(s: Session, project: Project, label: str, auto: bool = False,
             doc: dict | None = None) -> CompositionVersion | None:
    """Keep `doc` (default: the project's current composition). An automatic one equal to the
    newest snapshot is skipped."""
    doc = doc if doc is not None else project.composition
    if not doc:
        return None
    last = latest(s, project.id)
    if auto and last is not None and last.composition == doc:
        return None
    v = CompositionVersion(project_id=project.id, label=label[:80], auto=auto, composition=doc)
    s.add(v)
    s.flush()
    if auto:
        autos = s.exec(select(CompositionVersion)
                       .where(CompositionVersion.project_id == project.id,
                              CompositionVersion.auto == True)  # noqa: E712
                       .order_by(col(CompositionVersion.created_at).desc())).all()
        for old in autos[AUTO_KEEP:]:
            s.delete(old)
    return v


def before_save(s: Session, project: Project, label: str | None) -> None:
    """Called by compose.save_composition with the old state still on the project."""
    if not project.composition:
        return
    if label:
        snapshot(s, project, label)
        return
    last = latest(s, project.id)
    if last is None or utcnow() - _aware(last.created_at) >= AUTO_EVERY:
        snapshot(s, project, "autosave", auto=True)


def list_versions(s: Session, project_id: str) -> list[CompositionVersion]:
    return list(s.exec(select(CompositionVersion)
                       .where(CompositionVersion.project_id == project_id)
                       .order_by(col(CompositionVersion.created_at).desc())))
