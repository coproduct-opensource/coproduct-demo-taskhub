# taskhub — agent_05_ops OWNS this file.
# Multi-stage uv-native build. Two stages:
#   (1) builder  — uv image, resolves + installs deps into /app/.venv
#   (2) runtime  — slim python, copies /app/.venv, non-root user, HEALTHCHECK
#
# Build: `docker build -t taskhub demos/taskhub`
# Run:   `docker run --rm -p 8000:8000 -e TASKHUB_JWT_SECRET=... taskhub`

ARG UV_PYTHON_VERSION=3.12

FROM ghcr.io/astral-sh/uv:python${UV_PYTHON_VERSION}-bookworm-slim AS builder

WORKDIR /app

# Dependency layer — copy manifests first so the expensive `uv sync` is
# cached when only source changes. uv.lock is optional (demo may not have
# committed one yet); the shell glob degrades gracefully when absent.
COPY pyproject.toml ./
COPY uv.loc[k] ./

# Resolve + install runtime deps only. `--no-install-project` keeps the
# package itself out of this layer so source edits don't bust the cache.
RUN uv sync --no-dev --no-install-project

# Now install the project itself.
COPY src ./src
COPY migrations ./migrations
RUN uv sync --no-dev


FROM python:${UV_PYTHON_VERSION}-slim-bookworm AS runtime

ARG UV_PYTHON_VERSION=3.12

# Non-root user. uid/gid 10001 keeps us clear of host defaults.
RUN groupadd --system --gid 10001 taskhub \
 && useradd --system --uid 10001 --gid taskhub --home-dir /app --no-create-home taskhub

WORKDIR /app

# Copy the resolved venv + project source from builder.
COPY --from=builder --chown=taskhub:taskhub /app /app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

USER taskhub
EXPOSE 8000

# HEALTHCHECK hits the liveness endpoint defined in main.py.
# Uses python stdlib urllib so we don't need curl in the runtime image.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; \
sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/', timeout=3).status == 200 else 1)" \
  || exit 1

CMD ["uvicorn", "taskhub.main:app", "--host", "0.0.0.0", "--port", "8000"]
