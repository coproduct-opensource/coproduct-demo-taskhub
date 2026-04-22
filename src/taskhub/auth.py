"""JWT auth middleware — agent_03_auth OWNS this file.

Discharge of the day-1 stub. Exports:

    hash_password(plain) -> str                     # bcrypt 5.x, cost 12
    verify_password(plain, hashed) -> bool
    create_access_token(subject, expires_min=60) -> str   # HS256 via pyjwt
    decode_access_token(token) -> dict              # raises jwt.InvalidTokenError

    async def get_session(request) -> AsyncSession
        FastAPI dep — pulls the async session factory off `app.state.engine`
        (agent_05_ops wires that in lifespan). agent_02 may re-export or
        shadow this dep with a test override.

    async def require_auth(token, session) -> User
        FastAPI dep — decodes bearer token, loads User by email
        (= JWT subject), raises 401 on any failure. agent_02's task
        routes inject this via `Depends(require_auth)`.

    async def login(email, password, session) -> TokenResponse
        Called by agent_02's POST /users/login endpoint. Verifies creds,
        mints a fresh access token.

Honesty invariants:
  * every decode / lookup failure raises HTTPException(401) — never a
    silent allow-all.
  * `jwt.ExpiredSignatureError` ⊂ `jwt.InvalidTokenError` is caught and
    surfaced as 401 WWW-Authenticate: Bearer.
  * if `settings.jwt_secret` is the dev default, we `warnings.warn`
    once per process — but still sign (the dev workflow expects this).
"""
from __future__ import annotations

import warnings
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select

from taskhub.schemas import TokenResponse
from taskhub.settings import get_settings

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from taskhub.models import User


# ---------------------------------------------------------------------------
# Shared scheme — agent_02's router also imports this (so OpenAPI docs
# render the lock icon correctly).
# ---------------------------------------------------------------------------
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/users/login")


# bcrypt truncates passwords at 72 bytes. We enforce the limit up-front
# rather than relying on the library's silent truncation.
_BCRYPT_MAX_BYTES = 72


# One-shot warning — flipped the first time we sign with the dev default.
_DEV_SECRET_WARNED = False
_DEV_SECRET_DEFAULT = "dev-secret-CHANGE-IN-PRODUCTION"


_credentials_exception = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="could not validate credentials",
    headers={"WWW-Authenticate": "Bearer"},
)


# ---------------------------------------------------------------------------
# Password hashing
# ---------------------------------------------------------------------------
def _encode_password(plain: str) -> bytes:
    """UTF-8 encode + enforce bcrypt's 72-byte limit.

    bcrypt silently truncates; we raise ValueError so callers can't
    accidentally sign up "passwordA" and "passwordA<anything>" as the
    same user.
    """
    encoded = plain.encode("utf-8")
    if len(encoded) > _BCRYPT_MAX_BYTES:
        raise ValueError(
            f"password exceeds bcrypt's {_BCRYPT_MAX_BYTES}-byte limit"
        )
    return encoded


def hash_password(plain: str) -> str:
    """bcrypt-hash a plaintext password at cost factor 12."""
    digest = bcrypt.hashpw(_encode_password(plain), bcrypt.gensalt(rounds=12))
    return digest.decode("ascii")


def verify_password(plain: str, hashed: str) -> bool:
    """Constant-time compare `plain` against a bcrypt digest.

    Returns False on any verification failure (including malformed hashes
    or over-length passwords), NEVER raises — callers must interpret
    False as "reject."
    """
    try:
        encoded = _encode_password(plain)
    except ValueError:
        return False
    try:
        return bcrypt.checkpw(encoded, hashed.encode("ascii"))
    except (ValueError, TypeError):
        # Malformed hash / wrong scheme — treat as mismatch, don't leak.
        return False


# ---------------------------------------------------------------------------
# JWT mint + decode
# ---------------------------------------------------------------------------
def _warn_if_dev_secret(secret: str) -> None:
    global _DEV_SECRET_WARNED
    if secret == _DEV_SECRET_DEFAULT and not _DEV_SECRET_WARNED:
        warnings.warn(
            "taskhub.auth: signing JWTs with the dev-default jwt_secret. "
            "Set TASKHUB_JWT_SECRET in production.",
            RuntimeWarning,
            stacklevel=3,
        )
        _DEV_SECRET_WARNED = True


def create_access_token(subject: str, expires_min: int = 60) -> str:
    """Mint a signed HS256 access token for `subject` (typically email).

    The token carries `sub` + `exp` + `iat` claims. Algorithm + secret
    come from settings so agent_05_ops can rotate without patching here.
    """
    settings = get_settings()
    _warn_if_dev_secret(settings.jwt_secret)
    now = datetime.now(tz=timezone.utc)
    payload = {
        "sub": subject,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_min)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict:
    """Decode + verify an access token.

    Raises `jwt.InvalidTokenError` (or a subclass, e.g.
    `jwt.ExpiredSignatureError`) on ANY failure. Callers that need an
    HTTP response should wrap in `require_auth`; callers that want the
    raw JWT semantics can catch here.
    """
    settings = get_settings()
    # pyjwt raises InvalidTokenError / ExpiredSignatureError / etc.
    return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])


# ---------------------------------------------------------------------------
# Session dependency — pulls from app.state.engine
# ---------------------------------------------------------------------------
async def get_session(request: Request) -> "AsyncSession":
    """Yield an async SQLAlchemy session from `app.state.engine`.

    agent_05_ops's lifespan handler stashes the engine on app state;
    we build a single-shot session per request. agent_02 may override
    this with a test fixture via FastAPI's `dependency_overrides`.
    """
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    engine = getattr(request.app.state, "engine", None)
    if engine is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database engine not initialized",
        )
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session


# ---------------------------------------------------------------------------
# require_auth — the FastAPI dep agent_02's /tasks routes use
# ---------------------------------------------------------------------------
async def require_auth(
    token: str = Depends(oauth2_scheme),
    session: "AsyncSession" = Depends(get_session),
) -> "User":
    """Resolve the current User from a bearer token.

    Failure modes, all → HTTPException(401) with WWW-Authenticate:
      * malformed / expired / bad-signature token
      * token carries no `sub` claim
      * subject (email) not found in User table

    NEVER returns None / anonymous — if this function returns, the
    caller has an authenticated User.
    """
    from taskhub.models import User  # deferred — agent_01 owns the class

    try:
        payload = decode_access_token(token)
    except jwt.InvalidTokenError:
        # ExpiredSignatureError, DecodeError, InvalidSignatureError, etc.
        # are all subclasses — one catch covers them.
        raise _credentials_exception from None

    subject = payload.get("sub")
    if not subject or not isinstance(subject, str):
        raise _credentials_exception

    # Load by email. agent_01's User.email is unique → scalar_one_or_none.
    result = await session.execute(select(User).where(User.email == subject))
    user = result.scalar_one_or_none()
    if user is None:
        raise _credentials_exception
    return user


# ---------------------------------------------------------------------------
# login — called by agent_02's POST /users/login endpoint
# ---------------------------------------------------------------------------
async def login(email: str, password: str, session: "AsyncSession") -> TokenResponse:
    """Verify credentials and mint a fresh TokenResponse.

    Returns 401 on either "email not found" OR "bad password" — we
    intentionally collapse the two so an attacker can't enumerate
    registered emails.
    """
    from taskhub.models import User  # deferred — agent_01 owns the class

    result = await session.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None or not verify_password(password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = create_access_token(subject=user.email)
    return TokenResponse(access_token=token)
