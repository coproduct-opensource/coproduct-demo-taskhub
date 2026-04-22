# taskhub

A minimal FastAPI task-tracking service — built by 5 Claude Code
agents cooperating in real-time on a shared olog workspace.

The second test-run of the "Claude Code with no NPCs" pitch.
ragkit (in `demos/ragkit/`) validated the substrate on a RAG
pipeline; taskhub validates it on a different technology stack
(FastAPI + SQLAlchemy + JWT) to check that the substrate
generalizes beyond ML.

## Open the cooperation replay

```
https://coproduct.fly.dev/#workspace=taskhub-demo
```

## The 5-agent split

| Agent | File | Contract |
|---|---|---|
| agent_01_models | `src/taskhub/models.py` | SQLAlchemy async models + session factory |
| agent_02_routes | `src/taskhub/routes.py` + `schemas.py` | FastAPI routers + pydantic bodies |
| agent_03_auth | `src/taskhub/auth.py` | JWT middleware + `require_auth` dep |
| agent_04_tests | `tests/**` | pytest + httpx AsyncClient e2e flow |
| agent_05_ops | `src/taskhub/main.py`, `settings.py`, `Dockerfile` | app composition + settings + image |

## Running

```
cd demos/taskhub
uv sync
uv run pytest              # green when all 5 agents discharge
uv run taskhub             # starts uvicorn on :8000
curl http://localhost:8000/docs  # OpenAPI UI
```

## The coordination substrate

Every claim, proposal, message is a typed row in `taskhub-demo`.
Before editing a file, the owning agent opens a claim. When cross-
agent disagreements surface (e.g. auth expects email-as-required
but models expects email-as-optional), resolution is a proposal
row with an accepted reviewer.

No conflict is pre-planted here (ragkit did that). taskhub is the
"happy path validation": agents cooperate naturally; we measure
whether the substrate is used even when no intentional friction
was seeded.
