"""The e2e compose stack binds no host folder: docker creates a missing one as root, which blocks `git worktree remove`."""

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECRETS = {
    "MINIO_ROOT_USER": "u", "MINIO_ROOT_PASSWORD": "p", "MINIO_ACCESS_KEY": "u", "MINIO_SECRET_KEY": "p",
    "MINIO_ENDPOINT": "minio:9000", "MINIO_BUCKET": "b", "REDPANDA_BROKERS": "redpanda:9092",
    "KARAOKE_API_KEY": "k", "POSTGRES_PASSWORD": "p",
}  # fmt: skip
HOST_FOLDER_SETTINGS = ("MUSIC_DIR", "KARAOKE_DATA_DIR", "MINIO_DATA_DIR", "POSTGRES_DATA_DIR")


def e2e_services() -> dict[str, dict[str, list[dict[str, str]]]]:
    env = {k: v for k, v in os.environ.items() if k not in HOST_FOLDER_SETTINGS} | SECRETS
    result = subprocess.run(
        ["docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.e2e.yml", "config", "--format", "json"],  # noqa: S607
        cwd=ROOT, capture_output=True, text=True, check=True, env=env,
    )  # fmt: skip
    services: dict[str, dict[str, list[dict[str, str]]]] = json.loads(result.stdout)["services"]
    return services


def test_the_e2e_stack_bind_mounts_no_data_folder_from_the_worktree() -> None:
    """With nothing set, the base file would mount ./data/music, and docker would create it as root."""
    mounts = [
        (name, volume["source"])
        for name, service in e2e_services().items()
        for volume in service.get("volumes", [])
        if volume["type"] == "bind" and volume["source"].startswith(str(ROOT / "data"))
    ]
    assert mounts == []
