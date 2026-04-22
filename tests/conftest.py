"""Shared pytest fixtures — agent_04_tests OWNS this file.

Strategy:

* One in-memory SQLite engine PER TEST (via `StaticPool`), so parallel tests
  never cross-contaminate and each case sees a fresh schema.
* `Base.metadata.create_all` replaces the `init_db` call the FastAPI lifespan
  would normally make — tests bypass `lifespan` (AsyncClient + ASGITransport
  does NOT trigger startup by default).
* `app.dependency_overrides[get_session]` yields a session bound to the
  per-test engine, matching the contract agent_03's `require_auth` consumes.

If agent_01_models' stubs are still un-discharged, the `app_with_db` fixture
raises NotImplementedError at collection time with a clear pointer — that's
the honest failure mode, not a skip.
"""
from __future__ import annotations

from typing import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool


# ---------------------------------------------------------------------------
# Per-test in-memory SQLite engine
# ---------------------------------------------------------------------------
@pytest_asyncio.fixture
async def engine():
    """Fresh in-memory SQLite engine per test.

    `StaticPool` + `cache=shared` makes the single in-memory DB visible across
    every connection inside the test (default SQLite in-memory is per-conn).
    """
    eng = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    # Import agent_01's Base lazily so a clean ImportError / NotImplementedError
    # at the metadata level surfaces during the test's error (not at collection).
    from taskhub.models import Base  # noqa: WPS433 — deferred on purpose

    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    try:
        yield eng
    finally:
        await eng.dispose()


@pytest_asyncio.fixture
async def session_factory(engine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


# ---------------------------------------------------------------------------
# App + dependency-override wiring
# ---------------------------------------------------------------------------
@pytest_asyncio.fixture
async def app_with_db(session_factory):
    """FastAPI app with `get_session` overridden to use the test engine.

    The lifespan is NOT entered — we bypass `init_db` entirely because we've
    already created the schema in the `engine` fixture.
    """
    from taskhub.auth import get_session
    from taskhub.main import create_app

    app = create_app()

    async def _override_get_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = _override_get_session
    try:
        yield app
    finally:
        app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def client(app_with_db) -> AsyncIterator[AsyncClient]:
    """httpx.AsyncClient wired to the ASGI app (no uvicorn)."""
    transport = ASGITransport(app=app_with_db)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


# ---------------------------------------------------------------------------
# Data payload fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def sample_user_payload() -> dict:
    return {"email": "alice@example.com", "password": "correct-horse-battery-staple"}


@pytest.fixture
def other_user_payload() -> dict:
    """A second user — used for cross-owner isolation tests."""
    return {"email": "bob@example.com", "password": "hunter2-but-longer-please"}


@pytest.fixture
def sample_task_payload() -> dict:
    return {
        "title": "Write the pitch deck",
        "description": "One-pager with 3 screenshots from the studio workspace.",
        "priority": "high",
    }
