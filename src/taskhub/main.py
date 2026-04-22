"""FastAPI entrypoint — agent_05_ops OWNS this file.

Composes the 4 core modules into one app. agent_05 extends with
lifespan management, CORS, and a session-factory dependency that
routes can inject (so agent_02 doesn't have to thread engines by hand).
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from taskhub.models import get_engine, get_session_factory, init_db
from taskhub.routes import router_tasks, router_users
from taskhub.settings import get_settings

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger("taskhub")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: engine + session factory + schema. Shutdown: dispose engine.

    NOTE: `get_engine` / `get_session_factory` / `init_db` are owned by
    agent_01_models. Until taskhub-a01 lands they raise NotImplementedError,
    which is the honest behaviour — no fake lifecycle.
    """
    settings = get_settings()

    # Surface the dev-secret-in-prod footgun loudly but don't crash.
    if settings.jwt_secret == "dev-secret-CHANGE-IN-PRODUCTION":
        logger.warning(
            "TASKHUB_JWT_SECRET is the development default; "
            "set a real secret in production."
        )

    engine = await get_engine(settings.database_url)
    await init_db(engine)
    session_factory = await get_session_factory(engine)

    app.state.engine = engine
    app.state.session_factory = session_factory
    try:
        yield
    finally:
        await engine.dispose()


async def get_session(request: Request) -> AsyncIterator["AsyncSession"]:
    """FastAPI dependency — yields an AsyncSession per request.

    Routes declare `session: AsyncSession = Depends(get_session)` and get
    a properly-scoped session without knowing about the engine.
    """
    session_factory: "async_sessionmaker[AsyncSession]" = request.app.state.session_factory
    async with session_factory() as session:
        yield session


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="taskhub",
        description="Tiny task-tracking service built by 5 cooperating agents.",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=settings.docs_url,
        redoc_url=settings.redoc_url,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router_users)
    app.include_router(router_tasks)

    @app.get("/", tags=["meta"])
    async def root() -> dict[str, str]:
        """Liveness probe — used by Docker HEALTHCHECK."""
        return {"status": "ok", "service": "taskhub"}

    return app


# Re-export so routes can `from taskhub.main import get_session`.
__all__ = ["app", "create_app", "get_session", "lifespan", "main"]

app = create_app()


def main() -> None:
    """uvicorn entrypoint — `taskhub` CLI."""
    import uvicorn

    uvicorn.run(
        "taskhub.main:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
    )


if __name__ == "__main__":
    main()
