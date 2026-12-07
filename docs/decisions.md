# Decisions log

ADR-style, newest last. Each entry: context → decision → consequence. Decisions in the master
prompt's Section 3 are taken as given and not repeated here unless amended.

## D-001 Repo root is `vals/` (2026-12-07)
The prompt's tree shows `valorant-shorts-studio/`; the workspace folder is `vals/`. We use it as the
repo root rather than nesting.

## D-002 No whole-file CFR normalization at ingest (2026-12-07) — amends Section 3 "Time"
**Context:** OBS output is normally CFR already; re-encoding a whole recording costs disk and time before the creator has even picked a range. Disk is tight.
**Decision (creator-approved):**
- Ingest = copy original into storage + probe + 540p H.264 faststart proxy + contact sheet.
- When clip in/out is set, extract `[in − 2 s, out + 2 s]` re-encoded to CFR with NVENC (libx264 fallback), keeping all audio streams. Rendering (and transcription) work from this extract.
- Project timeline ms stay relative to the original source; the extract records its own `start_ms` offset so mapping is a subtraction.
**Consequence:** changing in/out beyond the padded window triggers a new extract job.

## D-003 Free-space guard (2026-12-07)
Every job checks free space on the storage volume before starting and fails with a clear error below 2 GB (`STUDIO_MIN_FREE_BYTES`).

## D-004 Storage in repo (2026-12-07)
`storage/` lives in the repo (gitignored), overridable via `STUDIO_STORAGE_DIR`. Clips are expected to be 1–2 min, 200–800 MB.

## D-005 Python 3.12 pinned via uv (2026-12-07)
System Python is 3.14; the backend pins `>=3.12,<3.13` and `.python-version` so uv uses its managed 3.12.

## D-006 Typer for the CLI (2026-12-07)
Well-maintained, typed, small. Entry point `studio = studio.cli:app`.

## D-007 No Alembic in M0 (2026-12-07)
Tables via `SQLModel.metadata.create_all`. Add Alembic once there is data worth migrating.
