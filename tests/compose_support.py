"""Helpers for the tests that read the resolved docker-compose files."""

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECRETS = {
    "MINIO_ROOT_USER": "u", "MINIO_ROOT_PASSWORD": "p", "MINIO_ACCESS_KEY": "u", "MINIO_SECRET_KEY": "p",
    "MINIO_ENDPOINT": "minio:9000", "MINIO_BUCKET": "b", "REDPANDA_BROKERS": "redpanda:9092",
    "KARAOKE_API_KEY": "k", "POSTGRES_PASSWORD": "p", "REDPANDA_SASL_USER": "rp-user", "REDPANDA_SASL_PASSWORD": "rp-pw",
}  # fmt: skip


def e2e_resolved(env: dict[str, str]) -> dict[str, dict[str, object]]:
    """`docker compose config` of the base file plus the e2e override, as compose resolves them under ENV (the stack's
    required secrets are filled in unless ENV sets them)."""
    result = subprocess.run(
        ["docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.e2e.yml", "config", "--format", "json"],  # noqa: S607
        cwd=ROOT, capture_output=True, text=True, check=True, env=SECRETS | env,
    )  # fmt: skip
    resolved: dict[str, dict[str, object]] = json.loads(result.stdout)
    return resolved


def base_resolved(env: dict[str, str]) -> dict[str, dict[str, object]]:
    """`docker compose config` of the base file alone, as compose resolves it under ENV."""
    result = subprocess.run(
        ["docker", "compose", "-f", "docker-compose.yml", "config", "--format", "json"],  # noqa: S607
        cwd=ROOT, capture_output=True, text=True, check=True, env=SECRETS | env,
    )  # fmt: skip
    resolved: dict[str, dict[str, object]] = json.loads(result.stdout)
    return resolved


def e2e_config(env: dict[str, str]) -> dict[str, dict[str, list[dict[str, str]]]]:
    """The services of the base file plus the e2e override, as compose resolves them under ENV."""
    services: dict[str, dict[str, list[dict[str, str]]]] = e2e_resolved(env)["services"]  # type: ignore[assignment]
    return services


def e2e_volumes(env: dict[str, str]) -> dict[str, dict[str, dict[str, str]]]:
    """The named volumes of the base file plus the e2e override, as compose resolves them under ENV."""
    volumes: dict[str, dict[str, dict[str, str]]] = e2e_resolved(env)["volumes"]  # type: ignore[assignment]
    return volumes


def environ_without(*prefixes_or_names: str) -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith(prefixes_or_names)}


def stack_environment(**extra: str) -> dict[str, str]:
    """The environment a compose test runs under: ours without any HOST_PORT_*, plus the stack's required secrets."""
    return environ_without("HOST_PORT_") | SECRETS | extra
