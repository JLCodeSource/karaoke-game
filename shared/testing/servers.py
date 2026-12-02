"""
Real MinIO and Redpanda for every service's integration tests (a pytest plugin: ``pytest_plugins =
("shared.testing.servers",)``): each started once per test run, removed at the end. karaoke_app adds Postgres
(karaoke_app/tests/pg.py), using the same helpers.

A server is reused instead of started when its variable points at one that is already running (CI does this):

=====================  ==========================================================================
TEST_MINIO_ENDPOINT    host:port, with TEST_MINIO_ACCESS_KEY and TEST_MINIO_SECRET_KEY
TEST_REDPANDA_BROKERS  host:port[,host:port]
TEST_SCHEMA_REGISTRY_URL  http://host:port (the same Redpanda's schema registry)
TEST_REDPANDA_SASL_USER, TEST_REDPANDA_SASL_PASSWORD  its login (the registry, proxy and admin API take it as basic auth)
TEST_REDPANDA_TLS_CA   the PEM file of the CA that signed its Kafka listener's certificate
TEST_REDPANDA_PROXY_URL, TEST_REDPANDA_ADMIN_URL  http://host:port of its HTTP proxy and admin API
TEST_DATABASE_URL      postgresql+asyncpg://user:password@host:port/postgres (karaoke_app/tests/pg.py)
=====================  ==========================================================================

These are deliberately not MINIO_ENDPOINT and friends, which a developer's .env points at the running game.

Each test gets its own buckets (``minio_storage``), topics (``new_topic``) and database rows, and they are removed when
it ends, so tests cannot see each other's data. Tests that use any of these servers are marked ``integration``
automatically: ``pytest -m "not integration"`` is the fast unit run on in-memory fakes. Without Docker (and without
the variable) the tests that need a server are skipped. If a run is killed, its containers carry the label
``karaoke-test`` (``make test-services-clean`` removes them).
"""

import contextlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Generic, TypeVar

import httpx
import pytest
from kafka import KafkaAdminClient
from kafka.admin import NewTopic
from kafka.errors import KafkaError
from minio import Minio

from shared.utils.minio import MinioClient
from shared.utils.redpanda import kafka_auth_settings, scram_settings

MINIO_IMAGE = "pgsty/silo@sha256:c20d112390b9a9ce8c11b8af95ad35bcaa62f4759663c09c936cd8d2b511f329"  # as docker-compose.yml
# v25.3.18, as docker-compose.yml
REDPANDA_IMAGE = (
    "docker.redpanda.com/redpandadata/redpanda@sha256:f932b4ebedf5711d4c19d3f38c428ee10208a162f232a313aa741e0271212f8a"
)
REDPANDA_USER = "karaoke-test"
T = TypeVar("T")
LABEL = "karaoke-test"
STARTUP_SECONDS = 90
SERVER_FIXTURES = {"minio", "redpanda", "schema_registry_url", "postgres_admin_url", "service_env"}
BUCKET_SETTINGS = {
    "MINIO_SOURCE_BUCKET": "source",
    "MINIO_LYRICS_BUCKET": "lyrics",
    "MINIO_VOCALS_BUCKET": "vocals",
    "MINIO_ACCOMPANIMENT_BUCKET": "accompaniment",
    "MINIO_MELODY_BUCKET": "melody",
    "MINIO_RECORDINGS_BUCKET": "recordings",
    "MINIO_PITCH_TRACES_BUCKET": "pitch-traces",
}


@dataclass(frozen=True)
class MinioServer:
    endpoint: str
    access_key: str
    secret_key: str

    def raw(self) -> Minio:
        return Minio(self.endpoint, access_key=self.access_key, secret_key=self.secret_key, secure=False)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if SERVER_FIXTURES.intersection(getattr(item, "fixturenames", ())):
            item.add_marker(pytest.mark.integration)


# containers -----------------------------------------------------------------------------------------------------


def _docker(*args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
    """Run the docker CLI (found on PATH) with fixed arguments of our own; output is captured as text."""
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("Docker is not installed and no TEST_* variable points at a server")
    return subprocess.run([docker, *args], capture_output=True, text=True, check=check)  # noqa: S603 - no shell, our own args


def _docker_or_skip(what: str) -> None:
    if _docker("info").returncode != 0:
        pytest.skip(f"{what}: Docker is not running and no TEST_* variable points at a server")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


@dataclass(frozen=True)
class Spec(Generic[T]):
    """One attempt at a container: its ``docker run`` arguments, how to tell it is ready, and what the test is given."""

    args: list[str]
    ready: Callable[[], bool]
    value: T


def _start(what: str, build: Callable[[], Spec[T]]) -> tuple[str, Spec[T]]:
    """``docker run`` the container and return its name. A failed start (a port or name race with another run) is
    tried once more with a fresh name and a newly built spec (so a new port); docker's stderr goes into the failure,
    and a container that a failed start left in the Created state is removed."""
    errors = []
    for _attempt in range(2):
        spec = build()
        name = f"{LABEL}-{what}-{uuid.uuid4().hex[:8]}"
        started = _docker("run", "-d", "--rm", "--name", name, "--label", LABEL, *spec.args)
        if started.returncode == 0:
            return name, spec
        _docker("rm", "-f", name)  # --rm does not remove a container that never started
        errors.append(started.stderr.strip())
    pytest.fail(f"{what} did not start (docker run failed twice):\n" + "\n".join(errors))


@contextlib.contextmanager
def served(what: str, build: Callable[[int], Spec[T]]) -> Iterator[T]:
    """Run a container on a free host port until the block ends, yielding what its spec says. ``build`` gets the port
    and is called again with a new one if the first start fails. ``ready`` is polled until it returns True."""
    _docker_or_skip(what)
    name, spec = _start(what, lambda: build(free_port()))
    try:
        deadline = time.monotonic() + STARTUP_SECONDS
        while not _quietly(spec.ready):
            if time.monotonic() > deadline:
                logs = _docker("logs", name)
                pytest.fail(f"{what} did not start in {STARTUP_SECONDS}s:\n{logs.stdout[-2000:]}{logs.stderr[-2000:]}")
            time.sleep(0.5)
        yield spec.value
    finally:
        _docker("rm", "-f", name)


@contextlib.contextmanager
def container(what: str, args: list[str], ready: Callable[[], bool]) -> Iterator[None]:
    """Run a container with fixed arguments until the block ends (see ``served`` for one that needs a fresh port)."""
    with served(what, lambda _port: Spec(args, ready, None)):
        yield


def _quietly(check: Callable[[], bool]) -> bool:
    try:
        return check()
    except (OSError, KafkaError, httpx.HTTPError):  # not listening yet (refused, reset, starting up)
        return False


@pytest.fixture(scope="session")
def minio() -> Iterator[MinioServer]:
    if endpoint := os.getenv("TEST_MINIO_ENDPOINT"):
        yield MinioServer(endpoint, os.environ["TEST_MINIO_ACCESS_KEY"], os.environ["TEST_MINIO_SECRET_KEY"])
        return

    def build(port: int) -> Spec[MinioServer]:
        server = MinioServer(f"127.0.0.1:{port}", "test-user", "test-password-not-a-secret")

        def ready() -> bool:
            with urllib.request.urlopen(f"http://{server.endpoint}/minio/health/live", timeout=2) as reply:
                healthy: bool = reply.status == 200
                return healthy

        args = ["-p", f"127.0.0.1:{port}:9000", "-e", f"MINIO_ROOT_USER={server.access_key}"]
        args += ["-e", f"MINIO_ROOT_PASSWORD={server.secret_key}", MINIO_IMAGE, "server", "/data"]
        return Spec(args, ready, server)

    with served("minio", build) as server:
        yield server


@dataclass(frozen=True)
class RedpandaServer:
    brokers: str
    registry_url: str | None  # None when a server given by TEST_REDPANDA_BROKERS has no TEST_SCHEMA_REGISTRY_URL
    user: str | None = None  # the SASL login (as the game's broker, which refuses clients without one)
    password: str | None = None
    proxy_url: str | None = None  # the HTTP proxy, which wants the same login as basic auth
    admin_url: str | None = None  # the admin API, which wants it too
    ca_file: str | None = None  # the CA that signed the broker's certificate: clients trust it (REDPANDA_TLS_CA)


@pytest.fixture(scope="session")
def redpanda_server() -> Iterator[RedpandaServer]:
    """The test Redpanda, with its login in REDPANDA_SASL_USER and REDPANDA_SASL_PASSWORD for the whole run, so every
    client built by the code under test (and ``kafka_auth_settings()`` in tests) logs in."""
    with _redpanda_server() as server, pytest.MonkeyPatch.context() as patch:
        if server.user and server.password:
            patch.setenv("REDPANDA_SASL_USER", server.user)
            patch.setenv("REDPANDA_SASL_PASSWORD", server.password)
        if server.ca_file:
            patch.setenv("REDPANDA_TLS_CA", server.ca_file)
        yield server


TLS_SCRIPT = Path(__file__).resolve().parents[2] / "ops" / "redpanda-tls.sh"
LISTENER = "main"  # the one listener of the test broker (the game's has an internal and an external one)


def _json(value: object) -> str:
    """Compact JSON, the form rpk's --set takes as a YAML flow value (spaces after the colons broke its parser)."""
    return json.dumps(value, separators=(",", ":"))


def broker_options(kafka_port: int, registry_port: int, proxy_port: int, user: str, password: str) -> list[str]:
    """Redpanda's arguments for a test broker set up like the game's: SCRAM login, TLS on the Kafka listener, HTTP basic
    auth on the registry and proxy, auth on the admin API. The certificate folder is mounted at /tls."""
    sasl = ["--set", "redpanda.enable_sasl=true", "--set", f"redpanda.superusers=['{user}']"]
    sasl += ["--set", "redpanda.admin_api_require_auth=true"]
    tls = {"name": LISTENER, "enabled": True, "cert_file": "/tls/broker.pem", "key_file": "/tls/broker.key"}
    http = {"name": LISTENER, "address": "0.0.0.0", "authentication_method": "http_basic"}  # noqa: S104 - in a container
    options = [
        ("redpanda.kafka_api_tls", [{**tls, "require_client_auth": False}]),
        ("schema_registry.schema_registry_api", [{**http, "port": registry_port}]),
        ("pandaproxy.pandaproxy_api", [{**http, "port": proxy_port}]),
    ]
    args = [arg for key, value in options for arg in ("--set", f"{key}={_json(value)}")]
    broker_tls = _json({"enabled": True, "truststore_file": "/tls/ca.pem", "require_client_auth": False})
    for client in ("schema_registry_client", "pandaproxy_client"):  # the registry and proxy are Kafka clients of it
        login = {
            "brokers": _json([{"address": "127.0.0.1", "port": kafka_port}]),  # they default to the game's internal port, 9092
            "broker_tls": broker_tls,
            "sasl_mechanism": "SCRAM-SHA-256",
            "scram_username": user,
            "scram_password": password,
        }
        args += [arg for key, value in login.items() for arg in ("--set", f"{client}.{key}={value}")]
    kafka = [f"--kafka-addr={LISTENER}://0.0.0.0:{kafka_port}", f"--advertise-kafka-addr={LISTENER}://127.0.0.1:{kafka_port}"]
    return [*sasl, *args, *kafka]


@contextlib.contextmanager
def _redpanda_server() -> Iterator[RedpandaServer]:
    if brokers := os.getenv("TEST_REDPANDA_BROKERS"):
        yield RedpandaServer(
            brokers,
            os.getenv("TEST_SCHEMA_REGISTRY_URL"),
            os.getenv("TEST_REDPANDA_SASL_USER"),
            os.getenv("TEST_REDPANDA_SASL_PASSWORD"),
            os.getenv("TEST_REDPANDA_PROXY_URL"),
            os.getenv("TEST_REDPANDA_ADMIN_URL"),
            os.getenv("TEST_REDPANDA_TLS_CA"),
        )
        return
    password = secrets.token_hex(16)
    tls_dir = Path(tempfile.mkdtemp(prefix="karaoke-test-tls-"))
    subprocess.run([str(TLS_SCRIPT), str(tls_dir)], check=True, capture_output=True)  # noqa: S603 - our own script
    ca_file = str(tls_dir / "ca.pem")

    def build(port: int) -> Spec[RedpandaServer]:
        registry_port, proxy_port, admin_port = free_port(), free_port(), free_port()
        server = RedpandaServer(
            f"127.0.0.1:{port}",
            f"http://127.0.0.1:{registry_port}",
            REDPANDA_USER,
            password,
            f"http://127.0.0.1:{proxy_port}",
            f"http://127.0.0.1:{admin_port}",
            ca_file,
        )

        def ready() -> bool:
            admin = KafkaAdminClient(
                bootstrap_servers=[server.brokers],
                request_timeout_ms=3000,
                **scram_settings(REDPANDA_USER, password, ca_file=ca_file),
            )
            try:
                admin.list_topics()
            finally:
                admin.close()
            return httpx.get(f"{server.registry_url}/subjects", auth=(REDPANDA_USER, password), timeout=2).status_code == 200

        args = [f"-p=127.0.0.1:{n}:{n}" for n in (port, registry_port, proxy_port)] + [f"-p=127.0.0.1:{admin_port}:9644"]
        args += [f"-v={tls_dir}:/tls:ro", "-e", f"RP_BOOTSTRAP_USER={REDPANDA_USER}:{password}"]
        args += [REDPANDA_IMAGE, "redpanda", "start", "--mode", "dev-container", "--smp", "1"]
        args += broker_options(port, registry_port, proxy_port, REDPANDA_USER, password)
        return Spec(args, ready, server)

    try:
        with served("redpanda", build) as server:
            yield server
    finally:
        shutil.rmtree(tls_dir, ignore_errors=True)


@pytest.fixture(scope="session")
def redpanda(redpanda_server: RedpandaServer) -> str:
    """The brokers, comma separated."""
    return redpanda_server.brokers


@pytest.fixture(scope="session")
def schema_registry_url(redpanda_server: RedpandaServer) -> str:
    """The schema registry of the test Redpanda (skips the test when the given server has none)."""
    if redpanda_server.registry_url is None:
        pytest.skip("TEST_SCHEMA_REGISTRY_URL is not set")
    return redpanda_server.registry_url


# per-test resources -------------------------------------------------------------------------------------------


@pytest.fixture
def minio_storage(minio: MinioServer, monkeypatch: pytest.MonkeyPatch) -> Iterator[MinioClient]:
    """A MinioClient on the test server, with this test's own set of song buckets (removed afterwards)."""
    monkeypatch.setenv("MINIO_ENDPOINT", minio.endpoint)
    monkeypatch.setenv("MINIO_ACCESS_KEY", minio.access_key)
    monkeypatch.setenv("MINIO_SECRET_KEY", minio.secret_key)
    monkeypatch.delenv("MINIO_SECURE", raising=False)
    prefix = f"t{uuid.uuid4().hex[:10]}"
    buckets = []
    for setting, role in BUCKET_SETTINGS.items():
        buckets.append(f"{prefix}-{role}")
        monkeypatch.setenv(setting, buckets[-1])
    yield MinioClient()
    raw = minio.raw()
    for bucket in buckets:
        if raw.bucket_exists(bucket):
            for obj in raw.list_objects(bucket, recursive=True):
                raw.remove_object(bucket, obj.object_name)
            raw.remove_bucket(bucket)


@pytest.fixture
def new_topic(redpanda: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[str], str]]:
    """Makes topics for this test only: ``new_topic("audio-commands")`` returns the real name. Deleted afterwards."""
    monkeypatch.setenv("REDPANDA_BROKERS", redpanda)
    admin = KafkaAdminClient(bootstrap_servers=redpanda.split(","), **kafka_auth_settings())
    made: list[str] = []

    def make(role: str) -> str:
        name = f"t{uuid.uuid4().hex[:10]}-{role}"
        admin.create_topics([NewTopic(name=name, num_partitions=1, replication_factor=1)])
        made.append(name)
        return name

    yield make
    with contextlib.suppress(Exception):
        if made:
            admin.delete_topics(made)
    admin.close()


@pytest.fixture(scope="module")
def minio_env(minio: MinioServer) -> Iterator[MinioServer]:
    """MINIO_* set to the test server for one module (for tests that build their own MinioClient)."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MINIO_ENDPOINT", minio.endpoint)
        patch.setenv("MINIO_ACCESS_KEY", minio.access_key)
        patch.setenv("MINIO_SECRET_KEY", minio.secret_key)
        patch.delenv("MINIO_SECURE", raising=False)
        yield minio


@pytest.fixture(scope="module")
def redpanda_env(redpanda: str) -> Iterator[str]:
    """REDPANDA_BROKERS set to the test server for one module (for tests that build their own RedpandaClient)."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("REDPANDA_BROKERS", redpanda)
        yield redpanda


@pytest.fixture(scope="session")
def service_env(minio: MinioServer, redpanda: str) -> Iterator[None]:
    """MINIO_* and REDPANDA_BROKERS set to the test servers for the whole run, for suites whose code reads them (the
    notes and separation services). MINIO_BUCKET is a default bucket name; tests that need their own make them."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MINIO_ENDPOINT", minio.endpoint)
        patch.setenv("MINIO_ACCESS_KEY", minio.access_key)
        patch.setenv("MINIO_SECRET_KEY", minio.secret_key)
        patch.setenv("MINIO_BUCKET", "test-bucket")
        patch.delenv("MINIO_SECURE", raising=False)
        patch.setenv("REDPANDA_BROKERS", redpanda)
        yield
