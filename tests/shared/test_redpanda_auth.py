# ruff: noqa: SLF001 - these tests check how the client builds its kafka-python objects
"""Every Redpanda client authenticates with SCRAM when REDPANDA_SASL_USER and REDPANDA_SASL_PASSWORD are set."""

import httpx
import pytest
from kafka import KafkaAdminClient
from kafka.errors import KafkaTimeoutError

from shared.testing.servers import RedpandaServer
from shared.utils import redpanda
from shared.utils.redpanda import RedpandaClient, kafka_auth_settings, scram_settings
from shared.utils.schema_registry import tls_verify

SCRAM = {
    "security_protocol": "SASL_PLAINTEXT",
    "sasl_mechanism": "SCRAM-SHA-256",
    "sasl_plain_username": "karaoke",
    "sasl_plain_password": "pw",
}


def clear_login(monkeypatch: pytest.MonkeyPatch) -> None:
    """No login and no TLS CA in the environment (the test servers set them for the whole run)."""
    for name in ("REDPANDA_SASL_USER", "REDPANDA_SASL_PASSWORD", "REDPANDA_TLS_CA"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def no_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_login(monkeypatch)


@pytest.fixture
def credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_login(monkeypatch)
    monkeypatch.setenv("REDPANDA_SASL_USER", "karaoke")
    monkeypatch.setenv("REDPANDA_SASL_PASSWORD", "pw")


@pytest.mark.usefixtures("credentials")
def test_credentials_in_the_environment_become_scram_settings() -> None:
    assert kafka_auth_settings() == SCRAM


@pytest.mark.usefixtures("credentials")
def test_a_trusted_ca_in_the_environment_moves_the_login_onto_tls(monkeypatch: pytest.MonkeyPatch) -> None:
    """The broker's Kafka listener is TLS: the clients trust the stack's own CA (REDPANDA_TLS_CA is a PEM file)."""
    monkeypatch.setenv("REDPANDA_TLS_CA", "/tls/ca.pem")
    assert kafka_auth_settings() == {**SCRAM, "security_protocol": "SASL_SSL", "ssl_cafile": "/tls/ca.pem"}


@pytest.mark.usefixtures("no_credentials")
def test_a_trusted_ca_without_a_login_is_plain_tls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDPANDA_TLS_CA", "/tls/ca.pem")
    assert kafka_auth_settings() == {"security_protocol": "SSL", "ssl_cafile": "/tls/ca.pem"}


@pytest.mark.usefixtures("credentials")
def test_scram_settings_over_tls_name_the_ca_it_trusts() -> None:
    assert redpanda.scram_settings("karaoke", "pw", ca_file="/x/ca.pem") == {
        **SCRAM,
        "security_protocol": "SASL_SSL",
        "ssl_cafile": "/x/ca.pem",
    }


@pytest.mark.usefixtures("no_credentials")
def test_without_credentials_a_client_connects_in_the_clear() -> None:
    assert kafka_auth_settings() == {}


@pytest.mark.parametrize("name", ["REDPANDA_SASL_USER", "REDPANDA_SASL_PASSWORD"])
@pytest.mark.usefixtures("no_credentials")
def test_half_a_login_is_a_configuration_error(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A lone user or password is a typo in .env: failing loudly beats silently connecting without a login."""
    monkeypatch.setenv(name, "x")
    with pytest.raises(redpanda.RedpandaClientError, match="REDPANDA_SASL_USER and REDPANDA_SASL_PASSWORD"):
        kafka_auth_settings()


class Capture:
    """Stands in for a kafka-python class and records how it was built."""

    built: dict[str, object]

    def __init__(self, *_topics: str, **kwargs: object) -> None:
        type(self).built = kwargs

    def list_topics(self) -> list[str]:
        return []


@pytest.mark.parametrize("attribute", ["KafkaAdminClient", "KafkaProducer", "KafkaConsumer"])
@pytest.mark.usefixtures("credentials")
@pytest.mark.asyncio
async def test_the_admin_client_producer_and_consumer_all_log_in(attribute: str, monkeypatch: pytest.MonkeyPatch) -> None:
    class Built(Capture):
        pass

    monkeypatch.setattr(redpanda, attribute, Built)
    client = RedpandaClient(brokers=["x:1"], schema_registry_url=None)
    if attribute == "KafkaAdminClient":
        await client.connect()
    elif attribute == "KafkaProducer":
        client._get_producer()
    else:
        client._get_consumer(["t"], group_id="g")
    assert {key: Built.built[key] for key in SCRAM} == SCRAM


# The test Redpanda (shared/testing/servers.py) runs with SASL on, like the game's.


def test_a_client_with_no_login_is_refused_by_the_real_broker(redpanda: str) -> None:
    with pytest.raises(KafkaTimeoutError):
        KafkaAdminClient(bootstrap_servers=redpanda.split(","), request_timeout_ms=3000)


def test_a_client_with_the_wrong_password_is_refused_by_the_real_broker(
    redpanda: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("REDPANDA_SASL_USER", "karaoke")
    monkeypatch.setenv("REDPANDA_SASL_PASSWORD", "not-the-password")
    with pytest.raises(KafkaTimeoutError):
        KafkaAdminClient(bootstrap_servers=redpanda.split(","), request_timeout_ms=3000, **kafka_auth_settings())


@pytest.mark.asyncio
async def test_a_client_with_the_login_works_against_the_real_broker(redpanda: str) -> None:
    client = RedpandaClient(brokers=[redpanda], schema_registry_url=None)
    try:
        await client.connect()
        assert await client.list_topics() is not None
    finally:
        await client.disconnect()


# TLS, and the HTTP APIs' login: all against the real broker (shared/testing/servers.py starts it like the game's) ---


def test_a_client_that_logs_in_over_plain_tcp_is_refused_by_the_real_broker(redpanda_server: RedpandaServer) -> None:
    """The right user and password, but sent in the clear: the Kafka listener is TLS only."""
    assert redpanda_server.user
    assert redpanda_server.password
    login = scram_settings(redpanda_server.user, redpanda_server.password)
    with pytest.raises(KafkaTimeoutError):
        KafkaAdminClient(bootstrap_servers=redpanda_server.brokers.split(","), request_timeout_ms=3000, **login)


def test_a_client_that_does_not_trust_the_brokers_ca_is_refused_by_the_real_broker(redpanda_server: RedpandaServer) -> None:
    """TLS, but with no CA to check the certificate against: a stranger's certificate would be refused the same way."""
    assert redpanda_server.user
    assert redpanda_server.password
    login = {**scram_settings(redpanda_server.user, redpanda_server.password), "security_protocol": "SASL_SSL"}
    with pytest.raises(KafkaTimeoutError):
        KafkaAdminClient(bootstrap_servers=redpanda_server.brokers.split(","), request_timeout_ms=3000, **login)


HTTP_APIS = {
    "schema registry": ("registry_url", "/subjects"),
    "HTTP proxy": ("proxy_url", "/topics"),
    "admin API": ("admin_url", "/v1/brokers"),
}


def http_status(redpanda_server: RedpandaServer, api: str, auth: tuple[str, str] | None) -> int:
    attribute, path = HTTP_APIS[api]
    base = getattr(redpanda_server, attribute)
    assert base, f"the test broker publishes no {api}"
    return httpx.get(base + path, auth=auth, timeout=10, verify=tls_verify()).status_code


@pytest.mark.parametrize("api", HTTP_APIS)
def test_the_http_apis_are_https_only(api: str, redpanda_server: RedpandaServer) -> None:
    """The login is HTTP basic: over plain HTTP it would travel in the clear."""
    attribute, path = HTTP_APIS[api]
    base = getattr(redpanda_server, attribute)
    assert base.startswith("https://")
    plain = "http://" + base.removeprefix("https://")
    with pytest.raises(httpx.HTTPError):
        httpx.get(plain + path, auth=(redpanda_server.user or "", redpanda_server.password or ""), timeout=10)


@pytest.mark.parametrize("api", HTTP_APIS)
def test_the_http_apis_are_refused_by_a_client_that_does_not_trust_the_ca(api: str, redpanda_server: RedpandaServer) -> None:
    attribute, path = HTTP_APIS[api]
    base = getattr(redpanda_server, attribute)
    with pytest.raises(httpx.ConnectError):
        httpx.get(base + path, auth=(redpanda_server.user or "", redpanda_server.password or ""), timeout=10)


@pytest.mark.parametrize("api", HTTP_APIS)
def test_the_http_apis_refuse_a_call_with_no_login(api: str, redpanda_server: RedpandaServer) -> None:
    assert http_status(redpanda_server, api, None) in {401, 403}


@pytest.mark.parametrize("api", HTTP_APIS)
def test_the_http_apis_refuse_a_wrong_password(api: str, redpanda_server: RedpandaServer) -> None:
    assert http_status(redpanda_server, api, (redpanda_server.user or "", "not-the-password")) in {401, 403}


@pytest.mark.parametrize("api", HTTP_APIS)
def test_the_http_apis_accept_the_broker_login(api: str, redpanda_server: RedpandaServer) -> None:
    assert redpanda_server.user
    assert redpanda_server.password
    assert http_status(redpanda_server, api, (redpanda_server.user, redpanda_server.password)) == 200
