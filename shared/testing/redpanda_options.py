"""The options a test Redpanda is started with, the same as the game's: SCRAM login, TLS on the Kafka listener and on the
schema registry, proxy and admin API, HTTP basic auth on the registry and proxy, auth on the admin API. Standard library
only: scripts/test-changed.sh runs it with
the system python3 (scripts/redpanda_test_args.py), and shared/testing/servers.py uses it for the pytest-started broker.
"""

import json

LISTENER = "main"  # the one listener of the test broker (the game's has an internal and an external one)


def _json(value: object) -> str:
    """Compact JSON, the form rpk's --set takes as a YAML flow value (spaces after the colons broke its parser)."""
    return json.dumps(value, separators=(",", ":"))


def container_options() -> list[str]:
    """docker run's options for a test broker: a memory cap with room above Redpanda's own --memory (the process, rpk and
    the tmpfs data), so a broker that grows anyway is killed alone, not the run's tests."""
    return ["--memory=1g"]


def broker_options(kafka_port: int, registry_port: int, proxy_port: int, user: str, password: str) -> list[str]:
    """Redpanda's arguments for a test broker set up like the game's: SCRAM login, TLS on the Kafka listener, HTTP basic
    auth on the registry and proxy, auth on the admin API. The certificate folder is mounted at /tls."""
    # Each Redpanda reserves ~11,000 of the kernel's 65,536 async I/O slots; capped, a run beside others still starts.
    # Left to itself it sizes its memory from the host's RAM (an idle test broker took ~3.6 GiB); 512M idles near 100 MiB.
    # On epoll the network takes none of them, leaving ~1,000 for the disk.
    limits = ["--max-networking-io-control-blocks=1000", "--reactor-backend=epoll", "--memory=512M", "--reserve-memory=0M"]
    tls = {
        "name": LISTENER,
        "enabled": True,
        "cert_file": "/tls/broker.pem",
        "key_file": "/tls/broker.key",
        "require_client_auth": False,
    }
    admin_tls = {key: value for key, value in tls.items() if key != "name"}
    http = {"name": LISTENER, "address": "0.0.0.0", "authentication_method": "http_basic"}  # noqa: S104 - in a container
    settings: dict[str, str] = {
        "redpanda.enable_sasl": "true",
        "redpanda.superusers": f"['{user}']",
        "redpanda.admin_api_require_auth": "true",
        "redpanda.kafka_api_tls": _json([tls]),
        "schema_registry.schema_registry_api": _json([{**http, "port": registry_port}]),
        "pandaproxy.pandaproxy_api": _json([{**http, "port": proxy_port}]),
        "schema_registry.schema_registry_api_tls": _json([tls]),
        "pandaproxy.pandaproxy_api_tls": _json([tls]),
        "redpanda.admin_api_tls": _json([admin_tls]),  # the admin listener has no name
    }
    broker_tls = _json({"enabled": True, "truststore_file": "/tls/ca.pem", "require_client_auth": False})
    for client in ("schema_registry_client", "pandaproxy_client"):  # the registry and proxy are Kafka clients of it
        login = {
            "brokers": _json([{"address": "127.0.0.1", "port": kafka_port}]),  # they default to the game's internal port, 9092
            "broker_tls": broker_tls,
            "sasl_mechanism": "SCRAM-SHA-256",
            "scram_username": user,
            "scram_password": password,
        }
        settings |= {f"{client}.{key}": value for key, value in login.items()}
    sets = [arg for key, value in settings.items() for arg in ("--set", f"{key}={value}")]
    kafka = [f"--kafka-addr={LISTENER}://0.0.0.0:{kafka_port}", f"--advertise-kafka-addr={LISTENER}://127.0.0.1:{kafka_port}"]
    return [*limits, *sets, *kafka]
