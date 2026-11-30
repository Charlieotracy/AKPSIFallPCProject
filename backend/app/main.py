"""App factory. There is deliberately no module-level `app`: importing this module must not
read the environment. Run with `uvicorn app.main:create_app --factory`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anthropic
from fastapi import FastAPI

from app.agent.orchestrator import build_decider
from app.api import chat, health, tasks
from app.config import Settings
from app.db.session import make_engine, make_sessionmaker


def _secret(value) -> str | None:
    return value.get_secret_value() if value is not None else None


def create_app(settings: Settings | None = None) -> FastAPI:
    # Both lines can raise, so a misconfigured app fails before it is returned:
    # a forbidden dev identity fails in Settings(), a prod app without DATABASE_URL in the second.
    settings = settings or Settings()
    database_url = settings.resolved_database_url
    anthropic_key = _secret(settings.anthropic_api_key)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = make_engine(database_url)
        app.state.engine = engine
        app.state.sessionmaker = make_sessionmaker(engine)
        # No key: /chat answers 503 instead of failing per request.
        llm = anthropic.AsyncAnthropic(api_key=anthropic_key) if anthropic_key else None
        app.state.llm_client = llm
        try:
            yield
        finally:
            if llm is not None:
                await llm.close()
            await engine.dispose()

    app = FastAPI(title="Jev UW backend", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.decider = build_decider(
        jev_api_key=_secret(settings.jev_api_key),
        jev_base_url=settings.jev_api_base_url,
        openrouter_key=_secret(settings.openrouter_api_key),
        openrouter_model=settings.openrouter_jev_model,
        anthropic_api_key=anthropic_key,
    )
    app.include_router(health.router)
    app.include_router(tasks.router)
    app.include_router(chat.router)
    return app
