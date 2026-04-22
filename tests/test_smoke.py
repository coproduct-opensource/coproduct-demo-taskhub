"""End-to-end smoke test — agent_04_tests OWNS this file.

This surfaces cross-agent coupling failures. `uv run pytest` must
be green when all 5 agents discharge.

Uses httpx AsyncClient against the FastAPI app (no uvicorn
process required). Dependency overrides inject a per-test
in-memory SQLite session (see conftest.py).

No `pytest.skip` — when an upstream agent's stub is still raising
`NotImplementedError` the test fails honestly with the traceback
pointing at the owing agent.
"""
from __future__ import annotations

from httpx import AsyncClient


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
async def _signup_and_login(
    client: AsyncClient,
    payload: dict,
) -> str:
    """Signup a user, then login; return the bearer token.

    Uses the OAuth2 password-grant form body on /users/login because
    agent_03's `oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/users/login")`
    is the documented contract — FastAPI's default password flow expects
    `username` + `password` as form fields.
    """
    signup = await client.post("/users/signup", json=payload)
    assert signup.status_code in (200, 201), (
        f"signup failed: {signup.status_code} {signup.text}"
    )

    login = await client.post(
        "/users/login",
        data={"username": payload["email"], "password": payload["password"]},
    )
    assert login.status_code == 200, f"login failed: {login.status_code} {login.text}"
    body = login.json()
    assert body.get("token_type", "bearer") == "bearer"
    token = body["access_token"]
    assert isinstance(token, str) and len(token) > 0
    return token


def _auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# Discharged stubs
# ---------------------------------------------------------------------------
async def test_signup_login_create_task_flow(
    client: AsyncClient,
    sample_user_payload: dict,
    sample_task_payload: dict,
) -> None:
    """Golden-path e2e: signup → login → POST /tasks → GET /tasks/{id}."""
    token = await _signup_and_login(client, sample_user_payload)

    create = await client.post(
        "/tasks/", json=sample_task_payload, headers=_auth_headers(token)
    )
    assert create.status_code in (200, 201), (
        f"create task failed: {create.status_code} {create.text}"
    )
    created = create.json()
    task_id = created["id"]
    assert created["title"] == sample_task_payload["title"]
    assert created["description"] == sample_task_payload["description"]
    assert created["priority"] == sample_task_payload["priority"]
    # default status should be todo
    assert created["status"] == "todo"

    read = await client.get(f"/tasks/{task_id}", headers=_auth_headers(token))
    assert read.status_code == 200, f"read task failed: {read.status_code} {read.text}"
    fetched = read.json()
    assert fetched["id"] == task_id
    assert fetched["title"] == sample_task_payload["title"]
    assert fetched["owner_id"] == created["owner_id"]


async def test_auth_required_on_tasks(
    client: AsyncClient,
    sample_task_payload: dict,
) -> None:
    """Every /tasks endpoint returns 401 without a valid bearer token.

    Covers all 5 task verbs: list, create, get, patch, delete. A silent
    allow-all on any of these would be a security regression that this
    test surfaces immediately.
    """
    # GET list
    r = await client.get("/tasks/")
    assert r.status_code == 401, f"GET /tasks/ should 401, got {r.status_code}"

    # POST create
    r = await client.post("/tasks/", json=sample_task_payload)
    assert r.status_code == 401, f"POST /tasks/ should 401, got {r.status_code}"

    # GET one
    r = await client.get("/tasks/1")
    assert r.status_code == 401, f"GET /tasks/1 should 401, got {r.status_code}"

    # PATCH
    r = await client.patch("/tasks/1", json={"title": "x"})
    assert r.status_code == 401, f"PATCH /tasks/1 should 401, got {r.status_code}"

    # DELETE
    r = await client.delete("/tasks/1")
    assert r.status_code == 401, f"DELETE /tasks/1 should 401, got {r.status_code}"

    # Also: a garbage token should 401, not 200/500.
    garbage = await client.get("/tasks/", headers=_auth_headers("not-a-real-jwt"))
    assert garbage.status_code == 401, (
        f"garbage bearer should 401, got {garbage.status_code}"
    )


# ---------------------------------------------------------------------------
# New coverage — agent_04 adds these on top of the two required discharges.
# ---------------------------------------------------------------------------
async def test_task_owner_isolation(
    client: AsyncClient,
    sample_user_payload: dict,
    other_user_payload: dict,
    sample_task_payload: dict,
) -> None:
    """User A cannot read User B's task.

    Two users, each with their own task. Crossing the ownership boundary
    MUST return 403 or 404 — NEVER 200 (which would leak a row) and never
    500 (which would indicate a broken isolation check).
    """
    alice_token = await _signup_and_login(client, sample_user_payload)
    bob_token = await _signup_and_login(client, other_user_payload)

    # Alice creates a task.
    a_create = await client.post(
        "/tasks/", json=sample_task_payload, headers=_auth_headers(alice_token)
    )
    assert a_create.status_code in (200, 201)
    alice_task_id = a_create.json()["id"]

    # Bob tries to read Alice's task.
    b_read = await client.get(
        f"/tasks/{alice_task_id}", headers=_auth_headers(bob_token)
    )
    assert b_read.status_code in (403, 404), (
        f"cross-owner read should be 403/404, got {b_read.status_code} "
        f"(leaked body: {b_read.text})"
    )

    # Bob tries to mutate Alice's task.
    b_patch = await client.patch(
        f"/tasks/{alice_task_id}",
        json={"title": "pwned"},
        headers=_auth_headers(bob_token),
    )
    assert b_patch.status_code in (403, 404), (
        f"cross-owner patch should be 403/404, got {b_patch.status_code}"
    )

    # Bob tries to delete Alice's task.
    b_del = await client.delete(
        f"/tasks/{alice_task_id}", headers=_auth_headers(bob_token)
    )
    assert b_del.status_code in (403, 404), (
        f"cross-owner delete should be 403/404, got {b_del.status_code}"
    )

    # Bob's /tasks listing must not include Alice's task.
    b_list = await client.get("/tasks/", headers=_auth_headers(bob_token))
    assert b_list.status_code == 200
    ids = [t["id"] for t in b_list.json()]
    assert alice_task_id not in ids, (
        f"Bob's /tasks listing leaked Alice's row: {ids}"
    )

    # Alice, meanwhile, CAN still read her own task — sanity invariant.
    a_read = await client.get(
        f"/tasks/{alice_task_id}", headers=_auth_headers(alice_token)
    )
    assert a_read.status_code == 200


async def test_task_update_patch(
    client: AsyncClient,
    sample_user_payload: dict,
    sample_task_payload: dict,
) -> None:
    """PATCH /tasks/{id} applies a partial update without clobbering fields.

    The important invariant: `TaskUpdate` is all-optional, and unset fields
    MUST survive round-trip untouched. A naive `model_dump()` without
    `exclude_unset=True` would set them to None and fail this test.
    """
    token = await _signup_and_login(client, sample_user_payload)

    created = await client.post(
        "/tasks/", json=sample_task_payload, headers=_auth_headers(token)
    )
    assert created.status_code in (200, 201)
    original = created.json()
    task_id = original["id"]
    original_description = original["description"]
    original_priority = original["priority"]

    # Patch only `status`.
    patch = await client.patch(
        f"/tasks/{task_id}",
        json={"status": "in_progress"},
        headers=_auth_headers(token),
    )
    assert patch.status_code == 200, f"PATCH failed: {patch.status_code} {patch.text}"
    updated = patch.json()
    assert updated["status"] == "in_progress", "status was not applied"
    assert updated["title"] == original["title"], "title must be untouched"
    assert updated["description"] == original_description, (
        "description must be untouched"
    )
    assert updated["priority"] == original_priority, "priority must be untouched"
    assert updated["id"] == task_id
    assert updated["owner_id"] == original["owner_id"]

    # Updated `updated_at` SHOULD advance (or at minimum not go backwards).
    assert updated["updated_at"] >= original["updated_at"]

    # Patch title only — status should stick from the previous patch.
    patch2 = await client.patch(
        f"/tasks/{task_id}",
        json={"title": "renamed"},
        headers=_auth_headers(token),
    )
    assert patch2.status_code == 200
    updated2 = patch2.json()
    assert updated2["title"] == "renamed"
    assert updated2["status"] == "in_progress", (
        "prior status update should persist across subsequent partial patches"
    )


# ---------------------------------------------------------------------------
# Smoke: schema-level import contract (no runtime deps)
# ---------------------------------------------------------------------------
def test_public_symbols_importable() -> None:
    """Every public surface each agent owes MUST at minimum import.

    Runs without a DB — surfaces a broken import BEFORE the e2e tests
    spend setup cost on it.
    """
    from taskhub import auth, main, models, routes, schemas, settings  # noqa: F401

    # auth — agent_03
    assert hasattr(auth, "hash_password")
    assert hasattr(auth, "verify_password")
    assert hasattr(auth, "create_access_token")
    assert hasattr(auth, "decode_access_token")
    assert hasattr(auth, "require_auth")
    assert hasattr(auth, "get_session")
    assert hasattr(auth, "oauth2_scheme")

    # models — agent_01
    assert hasattr(models, "Base")
    assert hasattr(models, "User")
    assert hasattr(models, "Task")
    assert hasattr(models, "get_engine")
    assert hasattr(models, "init_db")

    # routes — agent_02
    assert hasattr(routes, "router_users")
    assert hasattr(routes, "router_tasks")

    # schemas — agent_02
    assert hasattr(schemas, "UserCreate")
    assert hasattr(schemas, "UserRead")
    assert hasattr(schemas, "TaskCreate")
    assert hasattr(schemas, "TaskRead")
    assert hasattr(schemas, "TaskUpdate")
    assert hasattr(schemas, "TokenResponse")

    # main — agent_05
    assert hasattr(main, "create_app")
    assert hasattr(main, "app")
