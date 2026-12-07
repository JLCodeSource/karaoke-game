# MCP server: a thin client of the game's HTTP API, served on streamable HTTP behind Caddy (the mcp profile in
# docker-compose.yml). No ffmpeg, no models: only Python and the locked dependencies.

# Stage 1: Build and test (the tests use a fake of the HTTP API, so they need no servers)
# Base image pinned by digest (docs/security/dependencies.md); Dependabot bumps the digest.
# python:3.11-slim-bookworm built 2026-11-24 (checked 2026-12-01), as notes_service's.
FROM python:3.11-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1 AS builder
ENV UV_PYTHON_PREFERENCE=only-system
WORKDIR /app
RUN pip3 install uv
# Dependencies first, from the lockfile alone, so code changes reuse the cached dependency layer
COPY mcp_service/pyproject.toml mcp_service/uv.lock /app/
RUN uv sync
COPY mcp_service /app
ARG RUN_TESTS=1
RUN if [ "$RUN_TESTS" = "1" ]; then uv run pytest -q; fi

# Stage 2: Final runtime image
FROM python:3.11-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1
ENV UV_PYTHON_PREFERENCE=only-system
RUN pip3 install uv
ARG USERNAME=app
ARG USER_UID=1002
ARG USER_GID=1002
RUN groupadd --gid $USER_GID $USERNAME && useradd --uid $USER_UID --gid $USER_GID -m $USERNAME
WORKDIR /app
COPY mcp_service/pyproject.toml mcp_service/uv.lock /app/
RUN uv sync --no-dev --no-cache && chown -R $USERNAME:$USER_GID /app
COPY --chown=$USERNAME:$USER_GID mcp_service/main.py mcp_service/server.py /app/
USER $USERNAME
EXPOSE 8000
# ~/.cache is on the read-only root: anything using platformdirs caches under /tmp instead
ENV XDG_CACHE_HOME=/tmp/.cache
CMD ["/app/.venv/bin/python", "main.py"]
