"""Pydantic request/response schemas — agent_02_routes OWNS this file.

Contract:

    class UserCreate, UserRead, UserLogin    # auth flow
    class TaskCreate, TaskUpdate, TaskRead   # CRUD
    class TokenResponse                      # JWT response body

Day-1 stub: empty pydantic models. agent_02 fills per their
router needs.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from taskhub.types import Priority, TaskStatus


class UserCreate(BaseModel):
    """Signup request. agent_02 extends with validators."""

    email: EmailStr
    password: str = Field(min_length=8)


class UserRead(BaseModel):
    id: int
    email: EmailStr
    created_at: datetime


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = None
    priority: Priority = Priority.MEDIUM


class TaskUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    status: TaskStatus | None = None
    priority: Priority | None = None


class TaskRead(BaseModel):
    id: int
    title: str
    description: str | None
    status: TaskStatus
    priority: Priority
    owner_id: int
    created_at: datetime
    updated_at: datetime
