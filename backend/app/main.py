"""App factory. There is deliberately no module-level `app`: importing this module must not
read the environment. Run with `uvicorn app.main:create_app --factory`.

Offline by default: without ANTHROPIC_API_KEY, chat extraction uses deterministic rules
(app/agent/offline.py); without Jev credentials (OPENROUTER_API_KEY or JEV_API_KEY), every Jev
decision uses the offline rule-based decider. With Jev credentials, chat and ranking call the
configured Jev decider even when extraction is offline.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import anthropic
from fastapi import FastAPI

from app.agent.offline import OfflineDecider, OfflineLLM
from app.agent.orchestrator import build_decider
from app.api import actions, chat, dev, health, status, tasks, watches
from app.api.errors import install_error_handlers
from app.config import Settings
from app.courses.source import REPO_FIXTURES, FixtureCourseSource
from app.db.session import make_engine, make_sessionmaker
from app.services.context import AppContext
from app.watchers.seats import run_watcher


def _secret(value) -> str | None:
    return value.get_secret_value() if value is not None else None


def create_app(settings: Settings | None = None) -> FastAPI:
    # Both lines can raise, so a misconfigured app fails before it is returned:
    # a forbidden dev identity fails in Settings(), a prod app without DATABASE_URL in the second.
    settings = settings or Settings()
    database_url = settings.resolved_database_url
    anthropic_key = _secret(settings.anthropic_api_key)
    fixtures_dir = Path(settings.fixtures_dir) if settings.fixtures_dir else REPO_FIXTURES

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = make_engine(database_url)
        app.state.engine = engine
        app.state.sessionmaker = make_sessionmaker(engine)
        # No key: extraction runs offline (deterministic rules), never a 503.
        llm = anthropic.AsyncAnthropic(api_key=anthropic_key) if anthropic_key else OfflineLLM()
        app.state.llm_client = llm
        watcher = None
        if settings.watcher_enabled:
            watcher = asyncio.create_task(
                run_watcher(
                    app.state.sessionmaker, app.state.ctx.course_source,
                    interval=settings.watch_poll_seconds,
                )
            )
        try:
            yield
        finally:
            if watcher is not None:
                watcher.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await watcher
            await llm.close()
            await engine.dispose()

    app = FastAPI(title="Jev UW backend", version="0.2.0", lifespan=lifespan)
    app.state.settings = settings
    if settings.jev_credentials_configured:
        app.state.decider = build_decider(
            jev_api_key=_secret(settings.jev_api_key),
            jev_base_url=settings.jev_api_base_url,
            openrouter_key=_secret(settings.openrouter_api_key),
            openrouter_model=settings.openrouter_jev_model,
            anthropic_api_key=anthropic_key,
        )
    else:
        app.state.decider = OfflineDecider()
    app.state.ctx = AppContext(
        decider=app.state.decider,
        jev_enabled=settings.jev_credentials_configured,
        course_source=FixtureCourseSource(fixtures_dir / "courses" / "catalog.json"),
        fixtures_enabled=settings.fixture_routes_enabled,
        confirm_ttl_seconds=settings.confirm_token_ttl_seconds,
        watch_poll_seconds=settings.watch_poll_seconds,
        live_courses=settings.course_source == "browser",
    )
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(status.router)
    app.include_router(tasks.router)
    app.include_router(chat.router)
    app.include_router(actions.router)
    app.include_router(watches.router)
    if settings.fixture_routes_enabled:
        app.include_router(dev.build_router(fixtures_dir))
    return app
