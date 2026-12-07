"""The compose files expose and run the least the game needs (docs/security/containers-and-network.md)."""

import json
import os
import re
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from tests.compose_support import ROOT, stack_environment

FILES = ["docker-compose.yml", "docker-compose.e2e.yml"]
LOOPBACK = "127.0.0.1"
PROFILES = ["--profile", "https", "--profile", "mcp"]  # every optional service: Caddy and the MCP server
# (service, container port): what the home LAN may reach, and why. Everything else publishes on 127.0.0.1 only.
LAN_ALLOWED = {
    ("karaoke-app", 5000): "the API and the player: phones on the LAN open the game here",
    ("caddy", 443): "HTTPS for phones (the https profile): they need it for the microphone and camera",
    ("caddy", 80): "Caddy redirects plain http on this port to https",
}  # fmt: skip

Services = dict[str, dict[str, object]]


def compose_services(*, interpolate: bool = True, files: Sequence[str] = ()) -> Services:
    """Every service of ``files`` (default FILES: the base file plus the e2e override), with the https and mcp profiles on (so
    caddy and the MCP server are included)."""
    flag_files = [arg for name in files or FILES for arg in ("-f", name)]
    flags = [] if interpolate else ["--no-interpolate"]
    result = subprocess.run(  # noqa: S603
        ["docker", "compose", *flag_files, *PROFILES, "config", "--format", "json", *flags],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        env=stack_environment(),
    )
    services: Services = json.loads(result.stdout)["services"]
    return services


def published_ports(services: Services) -> list[tuple[str, int, str]]:
    """(service, container port, host address) for every published port; no address means every interface."""
    found = []
    for name, service in services.items():
        ports = service.get("ports", [])
        assert isinstance(ports, list)
        found.extend((name, int(port["target"]), str(port.get("host_ip", "0.0.0.0"))) for port in ports)  # noqa: S104
    return found


def test_only_the_allow_listed_ports_are_reachable_from_the_lan() -> None:
    exposed = {(name, port) for name, port, host in published_ports(compose_services()) if host != LOOPBACK}
    assert exposed == set(LAN_ALLOWED)


def test_every_lan_allow_list_entry_has_a_reason() -> None:
    assert all(len(reason) > 10 for reason in LAN_ALLOWED.values())


SECRET_NAME = re.compile(r"PASSWORD|SECRET|API_KEY|ACCESS_KEY|TOKEN", re.IGNORECASE)
REFERENCE = re.compile(r"\$\{(?P<name>\w+)(?P<modifier>[^}]*)\}")
# Every image we build: each one is held to the tests below, and to the image lists (tests/test_image_lists.py)
DOCKERFILES = sorted(str(path.relative_to(ROOT)) for path in ROOT.glob("*/Dockerfile"))


def service_of(dockerfile: str) -> str:
    """The compose service an image is built for: karaoke_app/Dockerfile -> karaoke-app."""
    return Path(dockerfile).parent.name.replace("_", "-")


def environment_of(service: dict[str, object]) -> dict[str, str]:
    """The service's variables; compose leaves a list of NAME=value strings when it does not interpolate."""
    environment = service.get("environment", {})
    if isinstance(environment, list):
        return dict(str(entry).split("=", 1) for entry in environment)
    assert isinstance(environment, dict)
    return {str(key): str(value) for key, value in environment.items()}


def test_secrets_come_from_the_environment_with_no_default_or_literal_value() -> None:
    """A password, key or token is `${NAME}` or `${NAME:?hint}` (so .env must set it), never a default or a literal."""
    problems = []
    for name, service in compose_services(interpolate=False).items():
        for key, value in environment_of(service).items():
            references = list(REFERENCE.finditer(value))
            for reference in references:
                modifier = reference["modifier"]
                if SECRET_NAME.search(reference["name"]) and modifier and not modifier.startswith((":?", "?")):
                    problems.append(f"{name}: {key} gives {reference['name']} a default ({reference['modifier']})")
            if SECRET_NAME.search(key) and not references:
                problems.append(f"{name}: {key} is a literal value")
    assert problems == []


def test_images_carry_no_secret_build_arguments_or_variables() -> None:
    """Build arguments and ENV of the final stage live on in the image history; the test-only first stage's do not."""
    problems = []
    for path in DOCKERFILES:
        final_stage = (ROOT / path).read_text().rsplit("\nFROM ", 1)[1]
        problems.extend(
            f"{path}: {line.strip()}"
            for line in final_stage.splitlines()
            if re.match(r"\s*(ARG|ENV)\s+\w*(PASSWORD|SECRET|KEY|TOKEN)", line, re.IGNORECASE)
        )
        build_args = compose_services()[service_of(path)]["build"]
        assert isinstance(build_args, dict)
        problems.extend(f"compose passes {arg} to {path}" for arg in build_args.get("args", {}) if SECRET_NAME.search(arg))
    assert problems == []


def test_env_example_lists_every_variable_compose_requires(tmp_path: Path) -> None:
    """Copying .env.example to .env and filling its blank secrets is enough to resolve the whole stack."""
    lines = (ROOT / ".env.example").read_text().splitlines()
    pairs = [line.split("=", 1) for line in lines if re.match(r"^[A-Z_]+=", line)]
    env_file = tmp_path / ".env"
    env_file.write_text(
        "".join(f"{key}={value or ('filled-in' if SECRET_NAME.search(key) else '')}\n" for key, value in pairs)
    )
    files = [arg for name in FILES for arg in ("-f", name)]
    result = subprocess.run(  # noqa: S603
        ["docker", "compose", *files, "--env-file", str(env_file), *PROFILES, "config", "--quiet"],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "")},
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("name", ["POSTGRES_PASSWORD", "MINIO_ROOT_PASSWORD", "MINIO_SECRET_KEY", "KARAOKE_API_KEY"])
def test_env_example_ships_no_real_secret(name: str) -> None:
    value = dict(re.findall(r"^(\w+)=(.*)$", (ROOT / ".env.example").read_text(), re.MULTILINE))[name]
    assert value in {"", "change-me-please"}


def writable_mounts(service: dict[str, object]) -> list[str]:
    volumes = [str(volume["target"]) for volume in service.get("volumes", [])]  # type: ignore[attr-defined]
    tmpfs = [str(path).split(":")[0] for path in service.get("tmpfs", [])]  # type: ignore[attr-defined]
    return volumes + tmpfs


OWN_SERVICES = [service_of(path) for path in DOCKERFILES]  # the services we build ourselves


def final_stage(path: str) -> list[str]:
    """The instructions of a Dockerfile's last stage, the one that ships."""
    return [line.strip() for line in (ROOT / path).read_text().rsplit("\nFROM ", 1)[1].splitlines()]


@pytest.mark.parametrize("path", DOCKERFILES)
def test_our_images_end_as_a_non_root_user(path: str) -> None:
    users = [line.split()[1] for line in final_stage(path) if line.startswith("USER ")]
    assert users, f"{path} never drops root"
    assert users[-1].split(":")[0] not in {"root", "0"}


@pytest.mark.parametrize("path", DOCKERFILES)
def test_our_images_give_their_user_no_way_back_to_root(path: str) -> None:
    text = "\n".join(final_stage(path))
    assert "sudo" not in text
    assert "NOPASSWD" not in text


@pytest.mark.parametrize("name", OWN_SERVICES)
def test_our_containers_drop_every_capability_and_cannot_gain_privileges(name: str) -> None:
    service = compose_services()[name]
    assert service.get("cap_drop") == ["ALL"]
    assert service.get("security_opt") == ["no-new-privileges:true"]


@pytest.mark.parametrize("name", OWN_SERVICES)
def test_our_containers_have_a_read_only_filesystem_with_a_writable_tmp(name: str) -> None:
    service = compose_services()[name]
    assert service.get("read_only") is True
    assert "/tmp" in writable_mounts(service)  # noqa: S108


@pytest.mark.parametrize("path", DOCKERFILES)
def test_our_images_start_without_uv_which_needs_a_writable_cache(path: str) -> None:
    """On a read-only root `uv run` dies creating ~/.cache/uv, so the image starts the virtualenv's own tools."""
    command = next(line for line in final_stage(path) if line.startswith("CMD "))
    assert "uv run" not in command
    assert "/app/.venv/bin/" in command


def image_environment(path: str) -> dict[str, str]:
    """The `ENV NAME=value` / `ENV NAME value` pairs the image's last stage sets."""
    pairs = {}
    for line in final_stage(path):
        match = re.match(r"ENV\s+(\w+)[=\s]\s*(\S+)", line)
        if match:
            pairs[match[1]] = match[2]
    return pairs


def locked_packages(path: str) -> set[str]:
    """Every package in the uv.lock next to the Dockerfile."""
    lock = (ROOT / path).parent / "uv.lock"
    return set(re.findall(r'^name = "([^"]+)"', lock.read_text(), re.MULTILINE))


def assert_set_inside_a_writable_mount(dockerfile: str, variable: str) -> None:
    """The variable (from the image's ENV or the compose service's environment) names a path under a writable mount."""
    service = compose_services()[service_of(dockerfile)]
    value = (image_environment(dockerfile) | environment_of(service)).get(variable)
    assert value, f"{dockerfile}: {variable} is not set, so the library writes beside its own files"
    assert any(value.startswith(mount.rstrip("/") + "/") for mount in writable_mounts(service)), value


@pytest.mark.parametrize("path", DOCKERFILES)
def test_numba_caches_compiled_code_inside_a_writable_mount(path: str) -> None:
    """numba (through librosa) writes its cache beside the library unless told where: on a read-only root it fails."""
    if not {"numba", "librosa"} & locked_packages(path):
        pytest.skip("this image does not use numba")
    assert_set_inside_a_writable_mount(path, "NUMBA_CACHE_DIR")


@pytest.mark.parametrize("path", DOCKERFILES)
def test_user_caches_go_to_a_writable_mount_not_the_read_only_home(path: str) -> None:
    """pooch, torch.hub and anything using platformdirs cache under ~/.cache, which a read-only root cannot hold."""
    assert_set_inside_a_writable_mount(path, "XDG_CACHE_HOME")
