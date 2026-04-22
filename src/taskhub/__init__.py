"""taskhub — minimal FastAPI task-tracking service.

Five agents cooperate on this codebase:
  agent_01_models  → src/taskhub/models.py (SQLAlchemy)
  agent_02_routes  → src/taskhub/routes.py + schemas.py (FastAPI)
  agent_03_auth    → src/taskhub/auth.py (JWT middleware)
  agent_04_tests   → tests/ (pytest + httpx async client)
  agent_05_ops     → Dockerfile + settings.py + main.py

Every cooperation event (claims, proposals, messages, threads) is a
row in the `taskhub-demo` olog workspace. The project is both the
product AND the case study.
"""
from taskhub.types import TaskStatus, Priority

__all__ = ["TaskStatus", "Priority"]
