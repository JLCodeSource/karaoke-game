# Notes service: SwiftF0 is a 132 KiB ONNX model that runs on the CPU, so there is no CUDA base image and no
# GPU reservation (the 4 GB card is left to the separator).

# Stage 1: Build and test
# Base image pinned by digest (docs/security/dependencies.md); Dependabot bumps the digest.
# python:3.11-slim-bookworm built 2026-11-24 (checked 2026-12-01).
FROM python:3.11-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1 AS builder
ENV UV_PYTHON_PREFERENCE=only-system
ENV PYTHONPATH=/app

WORKDIR /app
RUN apt-get update && export DEBIAN_FRONTEND=noninteractive \
    && apt-get -y install --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
RUN pip3 install uv
# Dependencies first, from the lockfile alone, so code changes reuse the cached dependency layer
COPY notes_service/pyproject.toml notes_service/uv.lock /app/
RUN uv sync
COPY notes_service /app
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

# Stage 2: Final runtime image
FROM python:3.11-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1
ENV UV_PYTHON_PREFERENCE=only-system
RUN apt-get update && export DEBIAN_FRONTEND=noninteractive \
    && apt-get -y install --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
RUN pip3 install uv
ARG USERNAME=app
ARG USER_UID=1001
ARG USER_GID=1001
RUN groupadd --gid $USER_GID $USERNAME && useradd --uid $USER_UID --gid $USER_GID -m $USERNAME
WORKDIR /app
COPY notes_service/pyproject.toml notes_service/uv.lock /app/
RUN uv sync --no-dev --no-cache && chown -R $USERNAME:$USER_GID /app
COPY --chown=$USERNAME:$USER_GID notes_service /app
COPY --chown=$USERNAME:$USER_GID shared /app/shared
USER $USERNAME
EXPOSE 5000
# ~/.cache is on the read-only root: pooch, torch.hub and platformdirs cache under /tmp instead
ENV XDG_CACHE_HOME=/tmp/.cache
# Listen on every interface inside the container (main.py defaults to 127.0.0.1 for local runs)
ENV HOST=0.0.0.0
CMD ["/app/.venv/bin/python", "main.py"]
