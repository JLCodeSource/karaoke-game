"""The schema registry client logs in with HTTP basic auth, as Redpanda's registry requires, from the broker's login."""

import base64
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from shared.testing.servers import free_port
from shared.utils.schema_registry import SchemaRegistry


class Recorder:
    """A registry that records the Authorization header of every request and answers `{}`."""

    def __init__(self) -> None:
        self.authorization: list[str | None] = []
        recorder = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                recorder.authorization.append(self.headers.get("Authorization"))
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.schemaregistry.v1+json")
                self.end_headers()
                self.wfile.write(b'{"schema": "{}"}')

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - the base class's signature
                pass

        self.server = HTTPServer(("127.0.0.1", free_port()), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def recorder() -> Iterator[Recorder]:
    made = Recorder()
    yield made
    made.server.shutdown()
    made.server.server_close()


def test_the_broker_login_goes_to_the_registry_as_basic_auth(recorder: Recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDPANDA_SASL_USER", "karaoke")
    monkeypatch.setenv("REDPANDA_SASL_PASSWORD", "pw:with:colons")
    SchemaRegistry(recorder.url).schema_text(1)
    expected = "Basic " + base64.b64encode(b"karaoke:pw:with:colons").decode()
    assert recorder.authorization == [expected]


def test_without_a_login_the_registry_is_asked_without_credentials(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("REDPANDA_SASL_USER", raising=False)
    monkeypatch.delenv("REDPANDA_SASL_PASSWORD", raising=False)
    SchemaRegistry(recorder.url).schema_text(1)
    assert recorder.authorization == [None]
