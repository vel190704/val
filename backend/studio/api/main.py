"""FastAPI app. Run: `uvicorn studio.api.main:app` (see Makefile `dev`)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from studio import services
from studio.api import (
    analysis,
    compose,
    exports,
    fs,
    jobs,
    library,
    match,
    media,
    pipeline,
    players,
    preferences,
    presets,
    projects,
    renders,
    system,
    versions,
    watch,
    youtube,
)
from studio.db.session import get_engine
from studio.media.source_ref import SourceUnavailable
from studio.storage import InsufficientDiskSpace

log = logging.getLogger("studio.api")


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        get_engine()  # creates tables
        yield

    app = FastAPI(title="VALORANT Shorts Studio", version="0.1.0", lifespan=lifespan)

    @app.exception_handler(services.NotFound)
    async def _nf(_req: Request, e: services.NotFound) -> JSONResponse:
        return JSONResponse({"detail": f"not found: {e}"}, status_code=404)

    @app.exception_handler(InsufficientDiskSpace)
    async def _disk(_req: Request, e: InsufficientDiskSpace) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=507)

    @app.exception_handler(SourceUnavailable)
    async def _src(_req: Request, e: SourceUnavailable) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=409)

    @app.get("/api/health")
    def health() -> dict:
        from studio.media.encoder import detect_h264_encoder

        return {"ok": True, "encoder": detect_h264_encoder()}

    for r in (projects.router, media.router, jobs.router, renders.router, fs.router,
              compose.router, library.router, players.router, versions.router,
              presets.router, analysis.router, exports.router, youtube.router,
              preferences.router, watch.router, match.router,
              pipeline.router, system.router):
        app.include_router(r, prefix="/api")
    return app


app = create_app()
