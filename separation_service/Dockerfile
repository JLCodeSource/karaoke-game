# Stage 1: Build and test
# Base image pinned by digest (docs/security/dependencies.md); Dependabot bumps the digest.
# python:3.11-slim-bookworm built 2026-11-24 (checked 2026-12-01).
FROM python:3.11-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1 AS builder

# Use the base image's Python: a uv-managed download would land in root's home, unreadable by the runtime user
ENV UV_PYTHON_PREFERENCE=only-system

ENV PYTHONPATH=/app

WORKDIR /app
# build-essential: diffq (an audio-separator dependency) is compiled from source
RUN apt-get update && export DEBIAN_FRONTEND=noninteractive \
    && apt-get -y install --no-install-recommends ffmpeg build-essential
RUN pip3 install uv
# ACCEL=cpu (default) or gpu: which separation runtime to install (dependency groups in pyproject.toml)
ARG ACCEL=cpu
# Dependencies first, from the lockfile alone, so code changes reuse the cached dependency layer
COPY separation_service/pyproject.toml separation_service/uv.lock /app/
RUN if [ "$ACCEL" = "gpu" ]; then uv sync --no-group cpu --group gpu; else uv sync; fi
COPY separation_service /app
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
    && apt-get -y install --no-install-recommends ffmpeg
RUN pip3 install uv
ARG USERNAME=vscode
ARG USER_UID=1000
ARG USER_GID=1000
RUN groupadd --gid $USER_GID $USERNAME && useradd --uid $USER_UID --gid $USER_GID -m $USERNAME
WORKDIR /app
COPY separation_service/pyproject.toml separation_service/uv.lock /app/
ARG ACCEL=cpu
# Install as root so the compiler can be installed and removed again in the same layer
RUN apt-get update && export DEBIAN_FRONTEND=noninteractive \
    && apt-get -y install --no-install-recommends build-essential \
    && if [ "$ACCEL" = "gpu" ]; then uv sync --no-dev --no-cache --no-group cpu --group gpu; else uv sync --no-dev --no-cache; fi \
    && apt-get -y purge build-essential && apt-get -y autoremove && rm -rf /var/lib/apt/lists/* \
    && chown -R $USERNAME:$USER_GID /app
COPY --chown=$USERNAME:$USER_GID separation_service /app
COPY --chown=$USERNAME:$USER_GID shared /app/shared

# ACCEL=gpu installs CUDA 13 PyTorch and onnxruntime-gpu with its CUDA/cuDNN wheels; no nvidia/cuda base image is
# needed. separation_engine.py calls onnxruntime.preload_dlls() so ONNX Runtime finds those libraries. Measured
# earlier on the RTX A1000 (4 GB): the fast model ran 3.96x real time on CUDA vs 1.15x on CPU, peaking at about
# 2.4 GB of GPU memory.
USER $USERNAME

# Expose the port
EXPOSE 5000

# librosa's numba compiles to a cache beside site-packages unless told otherwise; the root is read-only, so it goes
# under /tmp (a volume in docker-compose.yml). Set here, in the image, so every way of running it gets it.
ENV NUMBA_CACHE_DIR=/tmp/numba-cache

# ~/.cache is on the read-only root: pooch, torch.hub and platformdirs cache under /tmp instead
ENV XDG_CACHE_HOME=/tmp/.cache

# CPU-only unless the container is started with FORCE_CPU_MODE=false (docker-compose.yml does, for ACCEL=gpu).
ENV FORCE_CPU_MODE=true

# The FastAPI app (health endpoints) with the command loop running alongside; see main.py
CMD ["/app/.venv/bin/uvicorn", "main:app", "--host", "0.0.0.0", "--port", "5000"]
