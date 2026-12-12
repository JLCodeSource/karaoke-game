"""Helpers for the tests that read the resolved docker-compose files."""

import ast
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


def resolved(files: tuple[str, ...], env: dict[str, str]) -> dict[str, dict[str, object]]:
    """`docker compose config` of FILES as compose resolves them under ENV (the stack's required secrets are filled in
    unless ENV sets them)."""
    flags = [arg for name in files for arg in ("-f", name)]
    result = subprocess.run(  # noqa: S603 - FILES are this repository's compose files
        ["docker", "compose", *flags, "config", "--format", "json"],  # noqa: S607
        cwd=ROOT, capture_output=True, text=True, check=True, env=SECRETS | env,
    )  # fmt: skip
    config: dict[str, dict[str, object]] = json.loads(result.stdout)
    return config


def e2e_resolved(env: dict[str, str]) -> dict[str, dict[str, object]]:
    """The base file plus the e2e override, resolved under ENV."""
    return resolved(("docker-compose.yml", "docker-compose.e2e.yml"), env)


def base_resolved(env: dict[str, str]) -> dict[str, dict[str, object]]:
    """The base file alone, resolved under ENV."""
    return resolved(("docker-compose.yml",), env)


def service_settings(service: str, env: dict[str, str]) -> dict[str, object]:
    """What the base file gives SERVICE under ENV, as compose resolves it."""
    services = base_resolved(env)["services"]
    assert isinstance(services, dict)
    settings = services[service]
    assert isinstance(settings, dict)
    return settings


def service_environment(service: str, **env: str) -> dict[str, str]:
    """What the base file gives SERVICE as its environment under ENV."""
    environment = service_settings(service, stack_environment(**env))["environment"]
    assert isinstance(environment, dict)
    return {str(k): str(v) for k, v in environment.items()}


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


def module_constants(path: Path) -> dict[str, int]:
    """The integer constants a module defines at its top level, such as ``X = 3 * 2 * MIB``, read without importing it."""
    found: dict[str, int] = {}

    def value(node: ast.expr) -> int:
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            return node.value
        if isinstance(node, ast.Name):
            return found[node.id]
        assert isinstance(node, ast.BinOp), ast.dump(node)
        left, right = value(node.left), value(node.right)
        assert isinstance(node.op, ast.Mult | ast.Add), ast.dump(node)
        return left * right if isinstance(node.op, ast.Mult) else left + right

    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            try:
                found[node.targets[0].id] = value(node.value)
            except (AssertionError, KeyError):
                continue  # not a plain integer constant
    return found


def mounts_of(service: dict[str, object], kind: str = "bind") -> dict[str, dict[str, object]]:
    """The service's mounts of one KIND (bind, or volume for a named one) by container path; none when it mounts nothing."""
    volumes = service.get("volumes", [])
    assert isinstance(volumes, list)
    return {str(m["target"]): m for m in volumes if m["type"] == kind}
