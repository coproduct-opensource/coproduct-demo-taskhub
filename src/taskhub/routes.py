"""FastAPI routers — agent_02_routes OWNS this file.

Mounted layout::

    router_users @ /users
        POST /signup   → UserRead
        POST /login    → TokenResponse          # delegates to auth.login

    router_tasks @ /tasks  (every endpoint Depends(require_auth))
        GET    /                → list[TaskRead]
        POST   /                → TaskRead (201)
        GET    /{task_id}       → TaskRead
        PATCH  /{task_id}       → TaskRead
        DELETE /{task_id}       → 204 No Content

Ownership invariant: a task read/write MUST satisfy
``task.owner_id == current_user.id`` or the route returns 403.

Session flow: ``app.state.engine`` is set up by ``main.lifespan``
(agent_05_ops). ``get_session`` (this module) lazily builds a
session factory off that engine per-request.

Auth dep: ``require_auth`` is imported from ``taskhub.auth``
(agent_03_auth). Until agent_03 ships the real symbol, a
501-raising fallback is installed — NOT a silent allow-all.
Same pattern for ``auth.login``.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from taskhub import auth as _auth_mod
from taskhub.models import Task, User, get_session_factory
from taskhub.schemas import (
    TaskCreate,
    TaskRead,
    TaskUpdate,
    TokenResponse,
    UserCreate,
    UserRead,
)
from taskhub.types import TaskStatus

if TYPE_CHECKING:  # pragma: no cover
    pass


# --------------------------------------------------------------------------- #
# Dep: AsyncSession injected from app.state.engine.
# --------------------------------------------------------------------------- #


async def get_session(request: Request) -> "AsyncSession":
    """Yield an AsyncSession bound to the app-state engine.

    agent_05_ops' lifespan builds ``app.state.engine``. We lazily
    cache the session factory next to it so we don't rebuild per
    request.
    """
    engine = getattr(request.app.state, "engine", None)
    if engine is None:  # pragma: no cover — lifespan contract violation
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database engine not initialised",
        )
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        factory = await get_session_factory(engine)
        request.app.state.session_factory = factory
    async with factory() as session:
        yield session


# --------------------------------------------------------------------------- #
# Dep: require_auth — resolved from agent_03's module, or 501 stub until then.
# --------------------------------------------------------------------------- #


async def _require_auth_not_implemented() -> "User":
    """Fallback when agent_03_auth hasn't discharged yet.

    Deliberately 501 (not 401, not 200) — this way tests + integration
    can observe that auth is MISSING, not merely "user unknown".
    Honesty-first: no silent allow-all.
    """
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="require_auth not yet discharged (agent_03_auth)",
    )


async def require_auth(
    request: Request,
    session: Annotated["AsyncSession", Depends(get_session)],
) -> "User":
    """Stable dep used by task routes.

    Late-binds to ``taskhub.auth.require_auth`` — if agent_03 has
    shipped the real symbol we call it with the session we just
    acquired (agent_03's signature takes a session kwarg per its
    docstring). Otherwise we raise 501.

    We resolve via ``getattr`` each request (cheap dict lookup)
    rather than importing at module load, so swapping in the real
    auth module is a no-reload operation and tests can monkeypatch
    ``taskhub.auth.require_auth`` without touching this module.
    """
    dep = getattr(_auth_mod, "require_auth", None)
    if dep is None:
        await _require_auth_not_implemented()  # raises 501
        raise AssertionError("unreachable")  # pragma: no cover

    # agent_03's contract: require_auth(token=Depends(oauth2_scheme),
    # session=Depends(get_session)) → User. When we invoke as a plain
    # callable (not via FastAPI dep-resolution) we must provide the
    # token ourselves — oauth2_scheme is itself a starlette dep that
    # reads the Authorization header off the request.
    token = await _auth_mod.oauth2_scheme(request)
    return await dep(token=token, session=session)  # type: ignore[misc]


CurrentUser = Annotated["User", Depends(require_auth)]
SessionDep = Annotated["AsyncSession", Depends(get_session)]


# --------------------------------------------------------------------------- #
# /users router.
# --------------------------------------------------------------------------- #


router_users = APIRouter(prefix="/users", tags=["users"])


@router_users.post(
    "/signup",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
)
async def signup(payload: UserCreate, session: SessionDep) -> UserRead:
    """Create a new user. Email must be unique.

    Password hashing is delegated to ``auth.hash_password``. If
    agent_03 hasn't shipped it, return 501 — we refuse to store
    plaintext even as a stub.
    """
    # Uniqueness check — cheap + surfaces a clear 409 before we
    # bother hashing.
    existing = await session.execute(select(User).where(User.email == payload.email))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="email already registered",
        )

    hash_fn = getattr(_auth_mod, "hash_password", None)
    if hash_fn is None:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="hash_password not yet discharged (agent_03_auth)",
        )
    hashed = hash_fn(payload.password)

    now = datetime.now(timezone.utc)
    user = User(email=payload.email, hashed_password=hashed, created_at=now)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return UserRead.model_validate(user, from_attributes=True)


@router_users.post("/login", response_model=TokenResponse)
async def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    session: SessionDep,
) -> TokenResponse:
    """OAuth2 password flow. Returns a fresh bearer token.

    Delegates to ``auth.login(email, password, session)`` per
    agent_03's contract. The OAuth2PasswordRequestForm maps
    ``username`` → email (standard OAuth2 convention for
    email-as-identifier).
    """
    login_fn = getattr(_auth_mod, "login", None)
    if login_fn is None:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="auth.login not yet discharged (agent_03_auth)",
        )
    try:
        return await login_fn(email=form.username, password=form.password, session=session)
    except HTTPException:
        raise
    except ValueError:
        # agent_03 signals bad credentials via ValueError per common
        # idiom; translate to 401 so the client sees standard OAuth2.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )


# --------------------------------------------------------------------------- #
# /tasks router — every endpoint gated by require_auth.
# --------------------------------------------------------------------------- #


router_tasks = APIRouter(prefix="/tasks", tags=["tasks"])


def _assert_owner(task: Task, user: User) -> None:
    """Raise 403 if the caller doesn't own this task."""
    if task.owner_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="not the owner of this task",
        )


async def _get_task_or_404(session: AsyncSession, task_id: int) -> Task:
    task = await session.get(Task, task_id)
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"task {task_id} not found",
        )
    return task


@router_tasks.get("/", response_model=list[TaskRead])
async def list_tasks(current: CurrentUser, session: SessionDep) -> list[TaskRead]:
    """Return tasks owned by the current user, newest first."""
    result = await session.execute(
        select(Task)
        .where(Task.owner_id == current.id)
        .order_by(Task.created_at.desc())
    )
    rows = result.scalars().all()
    return [TaskRead.model_validate(r, from_attributes=True) for r in rows]


@router_tasks.post(
    "/",
    response_model=TaskRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_task(
    payload: TaskCreate,
    current: CurrentUser,
    session: SessionDep,
) -> TaskRead:
    now = datetime.now(timezone.utc)
    task = Task(
        title=payload.title,
        description=payload.description,
        status=TaskStatus.TODO,
        priority=payload.priority,
        owner_id=current.id,
        created_at=now,
        updated_at=now,
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)
    return TaskRead.model_validate(task, from_attributes=True)


@router_tasks.get("/{task_id}", response_model=TaskRead)
async def get_task(
    task_id: int,
    current: CurrentUser,
    session: SessionDep,
) -> TaskRead:
    task = await _get_task_or_404(session, task_id)
    _assert_owner(task, current)
    return TaskRead.model_validate(task, from_attributes=True)


@router_tasks.patch("/{task_id}", response_model=TaskRead)
async def update_task(
    task_id: int,
    payload: TaskUpdate,
    current: CurrentUser,
    session: SessionDep,
) -> TaskRead:
    task = await _get_task_or_404(session, task_id)
    _assert_owner(task, current)

    # Apply only the fields the client actually sent.
    changes = payload.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(task, field, value)
    if changes:
        task.updated_at = datetime.now(timezone.utc)

    await session.commit()
    await session.refresh(task)
    return TaskRead.model_validate(task, from_attributes=True)


@router_tasks.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(
    task_id: int,
    current: CurrentUser,
    session: SessionDep,
) -> None:
    task = await _get_task_or_404(session, task_id)
    _assert_owner(task, current)
    await session.delete(task)
    await session.commit()
    # FastAPI returns empty body on 204 when the function returns None.


__all__ = [
    "router_users",
    "router_tasks",
    "get_session",
    "require_auth",
]
