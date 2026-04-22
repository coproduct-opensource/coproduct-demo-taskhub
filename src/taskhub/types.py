"""Shared types — the interface contract every agent respects.

DO NOT EDIT WITHOUT A PROPOSAL. Types here sit at the boundary
between every pair of agents. Changes require a proposal row in
the taskhub-demo workspace and an accepted review from the
affected owners.
"""
from __future__ import annotations

from enum import Enum


class TaskStatus(str, Enum):
    """Lifecycle of a task."""

    TODO = "todo"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    CANCELLED = "cancelled"


class Priority(str, Enum):
    """Relative urgency."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"
