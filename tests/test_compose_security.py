"""The compose files expose and run the least the game needs (docs/security/containers-and-network.md)."""

import json
import os
import subprocess

from tests.compose_support import ROOT, SECRETS

FILES = ["docker-compose.yml", "docker-compose.e2e.yml"]
LOOPBACK = "127.0.0.1"
# (service, container port): what the home LAN may reach, and why. Everything else publishes on 127.0.0.1 only.
LAN_ALLOWED = {
    ("karaoke-app", 5000): "the API and the player: phones on the LAN open the game here",
    ("caddy", 443): "HTTPS for phones (the https profile): they need it for the microphone and camera",
    ("caddy", 80): "Caddy redirects plain http on this port to https",
}  # fmt: skip

Services = dict[str, dict[str, object]]


def compose_services(*, interpolate: bool = True) -> Services:
    """Every service of the base file plus the e2e override, with the https profile on (so caddy is included)."""
    files = [arg for name in FILES for arg in ("-f", name)]
    flags = [] if interpolate else ["--no-interpolate"]
    result = subprocess.run(  # noqa: S603
        ["docker", "compose", *files, "--profile", "https", "config", "--format", "json", *flags],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        env=_environment(),
    )
    services: Services = json.loads(result.stdout)["services"]
    return services


def _environment() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith("HOST_PORT_")} | SECRETS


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
