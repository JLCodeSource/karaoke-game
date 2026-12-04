"""Every image we build is on each list that builds or caches images: a service missing from one is an image CI never
checks or never caches (.github/workflows/ci.yml, docker-compose.cache*.yml, scripts/test-changed.sh)."""

import re

import pytest
import yaml

from tests.compose_support import ROOT
from tests.test_compose_security import DOCKERFILES

SERVICES = [path.split("/")[0] for path in DOCKERFILES]  # karaoke_app, mcp_service, ...


def compose_name(service: str) -> str:
    return service.replace("_", "-")


def test_the_images_are_found() -> None:
    assert {"karaoke_app", "mcp_service"} <= set(SERVICES)


@pytest.mark.parametrize("service", SERVICES)
def test_ci_lists_the_service_so_its_image_is_cached_after_a_merge(service: str) -> None:
    """The fast job's `services` output feeds the image-cache job's build."""
    loop = re.search(r"for s in ([\w ]+); do", (ROOT / ".github" / "workflows" / "ci.yml").read_text())
    assert loop, "no services loop in ci.yml"
    assert service in loop[1].split()


@pytest.mark.parametrize("cache_file", ["docker-compose.cache.yml", "docker-compose.cache-write.yml"])
@pytest.mark.parametrize("service", SERVICES)
def test_the_layer_cache_covers_the_service(service: str, cache_file: str) -> None:
    services = yaml.safe_load((ROOT / cache_file).read_text())["services"]
    build = services[compose_name(service)]["build"]
    assert f"scope={compose_name(service)}" in " ".join(build.get("cache_from", []) + build.get("cache_to", []))


@pytest.mark.parametrize("service", SERVICES)
def test_images_builds_the_service_when_it_changes(service: str) -> None:
    """test-changed.sh --images builds what `built` holds: each service's section adds its own image."""
    script = (ROOT / "scripts" / "test-changed.sh").read_text()
    in_loop = re.search(r"^for service in ([\w ]+); do$", script, re.MULTILINE)
    assert in_loop
    own_section = re.search(rf"^if wants {service}; then\n(?P<body>.*?)^fi$", script, re.MULTILINE | re.DOTALL)
    assert service in in_loop[1].split() or (own_section and "built+=" in own_section["body"])
