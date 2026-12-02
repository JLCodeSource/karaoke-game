"""karaoke-app trusts X-Forwarded-For only from Caddy: compose passes the proxy setting on and pins the network it is on."""

import ipaddress
import re

from tests.compose_support import ROOT, base_resolved, e2e_resolved, stack_environment

DEFAULT_SUBNET = "10.201.164.0/24"
# Docker hands its own networks out of 172.17.0.0/16 to 172.31.0.0/16, then 192.168.0.0/16: on a machine with a few
# compose projects every one of those is taken, and Docker refuses a network whose pool overlaps another's
DOCKERS_POOLS = [ipaddress.ip_network("172.16.0.0/12"), ipaddress.ip_network("192.168.0.0/16")]


def trusted_proxies(**env: str) -> str:
    """What the base file gives karaoke-app as TRUSTED_PROXIES under ENV."""
    environment = base_resolved(stack_environment(**env))["services"]["karaoke-app"]["environment"]  # type: ignore[index]
    return str(environment["TRUSTED_PROXIES"])  # type: ignore[index]


def subnet(**env: str) -> str:
    """The subnet the base file pins for the compose network under ENV."""
    return str(base_resolved(stack_environment(**env))["networks"]["default"]["ipam"]["config"][0]["subnet"])  # type: ignore[index]


def test_the_compose_network_is_pinned_outside_the_ranges_dockers_own_networks_use() -> None:
    pinned = ipaddress.ip_network(subnet())
    assert not any(pinned.overlaps(pool) for pool in DOCKERS_POOLS)
    assert pinned.prefixlen >= 24  # small: it holds a dozen containers, and leaves room for other 10.x networks
    assert str(pinned) == DEFAULT_SUBNET


def test_the_subnet_is_read_from_the_environment_not_fixed_in_the_file() -> None:
    assert subnet(COMPOSE_SUBNET="10.99.0.0/24") == "10.99.0.0/24"
    assert subnet() != subnet(COMPOSE_SUBNET="10.99.0.0/24")


def test_by_default_the_app_trusts_the_pinned_subnet_and_nothing_wider() -> None:
    assert trusted_proxies() == DEFAULT_SUBNET


def test_trusted_proxies_in_env_reaches_the_app() -> None:
    assert trusted_proxies(TRUSTED_PROXIES="10.9.0.1, 10.8.0.0/16") == "10.9.0.1, 10.8.0.0/16"


def test_moving_the_subnet_moves_the_default_trust_with_it() -> None:
    """A user whose Docker bridge range clashes sets COMPOSE_SUBNET once, and the app still trusts only that network."""
    assert subnet(COMPOSE_SUBNET="10.77.0.0/24") == "10.77.0.0/24"
    assert trusted_proxies(COMPOSE_SUBNET="10.77.0.0/24") == "10.77.0.0/24"


def test_the_e2e_stack_does_not_pin_a_subnet_so_it_can_run_beside_the_live_stack() -> None:
    """Two compose projects cannot hold the same subnet: the e2e run, next to a live stack, gets Docker's own pick."""
    default = e2e_resolved(stack_environment())["networks"]["default"]  # type: ignore[index]
    assert "ipam" not in default or not default["ipam"]  # type: ignore[operator]


def test_env_example_documents_both_settings() -> None:
    text = (ROOT / ".env.example").read_text()
    assert re.search(r"^TRUSTED_PROXIES=", text, re.MULTILINE)
    assert re.search(r"^COMPOSE_SUBNET=", text, re.MULTILINE)
