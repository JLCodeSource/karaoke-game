"""The schema registry client logs in with HTTP basic auth, as Redpanda's registry requires, from the broker's login."""

import base64
from collections.abc import Iterator

import pytest

from shared.utils.schema_registry import SchemaRegistry
from tests.shared.test_schema_registry_client import Stub


@pytest.fixture
def recorder() -> Iterator[Stub]:
    made = Stub(200, b'{"schema": "{}"}')
    yield made
    made.close()


def test_the_broker_login_goes_to_the_registry_as_basic_auth(recorder: Stub, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDPANDA_SASL_USER", "karaoke")
    monkeypatch.setenv("REDPANDA_SASL_PASSWORD", "pw:with:colons")
    SchemaRegistry(recorder.url).schema_text(1)
    expected = "Basic " + base64.b64encode(b"karaoke:pw:with:colons").decode()
    assert recorder.authorization == [expected]


def test_without_a_login_the_registry_is_asked_without_credentials(recorder: Stub, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REDPANDA_SASL_USER", raising=False)
    monkeypatch.delenv("REDPANDA_SASL_PASSWORD", raising=False)
    SchemaRegistry(recorder.url).schema_text(1)
    assert recorder.authorization == [None]
