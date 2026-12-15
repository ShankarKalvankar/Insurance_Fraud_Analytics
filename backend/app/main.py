"""FastAPI app. Run: .venv/bin/uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import get_settings
from .db import sqlite_engine
from .routers import alerts, audit, auth, claims, live, model, overview, runs, settings, uploads

log = logging.getLogger("fraud.api")


class BodyLimitMiddleware:
    """Refuse an oversized upload body before it is buffered: by Content-Length when sent, else while it streams in."""

    def __init__(self, app):
        self.app = app

    @staticmethod
    def limit_for(path: str) -> int:
        from .services import upload_validation as V

        if path.rstrip("/") == "/api/uploads/batch":
            return V.MAX_SPREADSHEET_BYTES + 256 * 1024
        return V.MAX_DOCS_PER_CLAIM * V.MAX_DOCUMENT_BYTES + 1024 * 1024

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or not scope["path"].startswith("/api/uploads")
        ):
            return await self.app(scope, receive, send)
        limit = self.limit_for(scope["path"])
        cl = dict(scope["headers"]).get(b"content-length")
        if cl and cl.isdigit() and int(cl) > limit:
            return await JSONResponse(
                {"detail": f"The upload is larger than the {limit // 2**20} MB limit"}, status_code=413
            )(scope, receive, send)
        seen = 0

        async def counted():
            nonlocal seen
            msg = await receive()
            if msg["type"] == "http.request":
                seen += len(msg.get("body", b""))
                if seen > limit:
                    raise HTTPException(413, f"The upload is larger than the {limit // 2**20} MB limit")
            return msg

        await self.app(scope, counted, send)


def create_app() -> FastAPI:
    s = get_settings()

    @asynccontextmanager
    async def lifespan(_app):
        sqlite_engine()  # creates the app-state tables
        bad = s.insecure_defaults()
        if bad and not s.dev_mode:
            raise RuntimeError(
                f"Refusing to start: {', '.join(bad)} still has the default value. Set it in .env "
                "(see .env.example), or set DEV_MODE=true for local development only."
            )
        if bad:
            log.warning("DEV_MODE=true: running with default credentials (%s). Never expose this.", bad)
        from .agent.runner import fail_interrupted_runs

        fail_interrupted_runs()
        yield

    app = FastAPI(title="Insurance Fraud Platform API (synthetic data)", version="0.4.0", lifespan=lifespan)
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in s.cors_origins.split(",") if o.strip()],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    for r in (
        auth.router,
        live.router,
        runs.router,  # before claims: /claims/live/replay must win over /claims/{claim_id}
        claims.router,
        overview.router,
        model.router,
        alerts.router,
        audit.router,
        settings.router,
        uploads.router,
    ):
        app.include_router(r, prefix="/api")

    @app.get("/api/health")
    def health():
        return {"status": "ok", "database_built": s.duckdb_path.exists(), "llm_provider": s.llm_provider}

    return app


app = create_app()
