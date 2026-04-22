"""SQLAlchemy models — agent_01_models OWNS this file.

Contract (interface agent_02_routes consumes):

    class Base(AsyncAttrs, DeclarativeBase): ...

    class User(Base):
        id: int; email: str (unique); hashed_password: str;
        created_at: datetime

    class Task(Base):
        id: int; title: str; description: str | None;
        status: TaskStatus; priority: Priority;
        owner_id: int (FK → User.id);
        created_at: datetime; updated_at: datetime

    async def get_engine(url: str) -> AsyncEngine: ...
    async def get_session_factory(engine) -> async_sessionmaker: ...
    async def init_db(engine) -> None: ...  # create_all for demo
                                             # alembic for prod

Discharged in PR taskhub-a01: SQLAlchemy 2.0 async + DeclarativeBase
with Mapped[] annotations and native Enum columns so the database
rejects invalid status / priority values at write time.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Enum as SAEnum
from sqlalchemy import ForeignKey, String, func
from sqlalchemy.ext.asyncio import (
    AsyncAttrs,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from taskhub.types import Priority, TaskStatus


class Base(AsyncAttrs, DeclarativeBase):
    """Declarative base for all ORM models.

    Mixes `AsyncAttrs` so lazy-loaded attributes are awaitable under the
    async session (`await user.awaitable_attrs.tasks`).
    """


class User(Base):
    """A signed-up user. email is the natural login key."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
    )

    tasks: Mapped[list["Task"]] = relationship(
        back_populates="owner",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class Task(Base):
    """A single task owned by a User."""

    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    # Native Enum columns — the DB rejects invalid values at write time,
    # not just the Python layer.
    status: Mapped[TaskStatus] = mapped_column(
        SAEnum(
            TaskStatus,
            name="task_status",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=32,
        ),
        nullable=False,
        default=TaskStatus.TODO,
    )
    priority: Mapped[Priority] = mapped_column(
        SAEnum(
            Priority,
            name="task_priority",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=16,
        ),
        nullable=False,
        default=Priority.MEDIUM,
    )
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    owner: Mapped[User] = relationship(back_populates="tasks", lazy="selectin")


# ---------------------------------------------------------------------------
# Engine / session helpers.
#
# NOTE: get_engine is `async def` per the contract in the module docstring,
# but SQLAlchemy's `create_async_engine` is synchronous. The async signature
# is kept so agent_02_routes / agent_05_ops can `await get_engine(...)`
# uniformly from their lifespan hooks without branching on sync/async here.
#
# For the demo we use `init_db` (metadata.create_all). Production would swap
# this for alembic migrations driven off `Base.metadata`. That's deferred —
# this file owns the schema source of truth either way.
# ---------------------------------------------------------------------------


async def get_engine(url: str) -> AsyncEngine:
    """Construct an AsyncEngine for the given database URL.

    Use e.g. `sqlite+aiosqlite:///./taskhub.db` for the demo backend.
    """
    return create_async_engine(url, future=True)


async def get_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Build a session factory bound to the given engine.

    `expire_on_commit=False` so response serializers can still read
    attribute values after a commit (typical FastAPI pattern).
    """
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


async def init_db(engine: AsyncEngine) -> None:
    """Create all tables. Demo-only; prod uses alembic."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
