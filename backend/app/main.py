"""FastAPI app. Run: .venv/bin/uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .db import sqlite_engine
from .routers import alerts, audit, auth, claims, live, model, overview, runs, settings

log = logging.getLogger("fraud.api")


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
    ):
        app.include_router(r, prefix="/api")

    @app.get("/api/health")
    def health():
        return {"status": "ok", "database_built": s.duckdb_path.exists(), "llm_provider": s.llm_provider}

    return app


app = create_app()
