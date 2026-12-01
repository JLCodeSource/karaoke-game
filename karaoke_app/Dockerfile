# Stage 1: Build and test
FROM python:3.15-slim-bookworm AS builder
ENV UV_PYTHON_PREFERENCE=only-system
ENV PYTHONPATH=/app
RUN apt-get update && apt-get -y install --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN pip3 install uv
# Dependencies first, from the lockfile alone, so code changes reuse the cached dependency layer
COPY karaoke_app/pyproject.toml karaoke_app/uv.lock /app/
RUN uv sync
COPY karaoke_app /app
COPY shared /app/shared
# The tests need MinIO and Redpanda: CI starts them and builds with host networking.
# Build with --build-arg RUN_TESTS=0 where those services are not available.
ARG RUN_TESTS=1
# Service endpoints and extra pytest arguments come from the build (CI builds with host networking).
ARG MINIO_ENDPOINT
ARG MINIO_ACCESS_KEY
ARG MINIO_SECRET_KEY
ARG MINIO_BUCKET
ARG REDPANDA_BROKERS
ARG PYTEST_ARGS=""
RUN if [ "$RUN_TESTS" = "1" ]; then uv run pytest --maxfail=1 --disable-warnings -m "not api and not slow" $PYTEST_ARGS; fi

# Stage 2: Compile the player's TypeScript next to its sources (the pages load the .js as ES modules)
FROM node:25-slim AS player
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend /app
RUN npm run build && rm -rf node_modules

# Stage 3: Final runtime image (serves the API and the static player)
FROM python:3.15-slim-bookworm
ENV UV_PYTHON_PREFERENCE=only-system
RUN apt-get update && apt-get -y install --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*  # decodes the vocal stem for lyric alignment
RUN pip3 install uv
ARG USERNAME=app
ARG USER_UID=1000
ARG USER_GID=1000
RUN groupadd --gid $USER_GID $USERNAME && useradd --uid $USER_UID --gid $USER_GID -m $USERNAME
WORKDIR /app
COPY karaoke_app/pyproject.toml karaoke_app/uv.lock /app/
RUN uv sync --no-dev --no-cache && chown -R $USERNAME:$USER_GID /app
COPY --chown=$USERNAME:$USER_GID karaoke_app /app
COPY --chown=$USERNAME:$USER_GID shared /app/shared
COPY --chown=$USERNAME:$USER_GID --from=player /app /app/frontend
USER $USERNAME
EXPOSE 5000
# ~/.cache is on the read-only root: pooch, torch.hub and platformdirs cache under /tmp instead
ENV XDG_CACHE_HOME=/tmp/.cache
# Listen on every interface inside the container (main.py defaults to 127.0.0.1 for local runs)
ENV HOST=0.0.0.0
CMD ["/app/.venv/bin/python", "main.py"]
