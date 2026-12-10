"""Characterisation: SchemaRegistry against a registry that answers wrongly, and against the real one for a missing id.

The wrong answers come from a small real HTTP server (the Redpanda registry never replies with a list, or without an id).
"""

import json
import ssl
import subprocess
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from shared.testing.servers import free_port
from shared.utils.schema_registry import SchemaRegistry, SchemaRegistryError, subject_for
from tests.compose_support import ROOT
from tests.shared.ping_model import Ping


class Stub:
    """A registry that gives every request the same status and body."""

    def __init__(self, status: int, body: bytes) -> None:
        self.status, self.body = status, body
        self.requests: list[tuple[str, str, bytes]] = []
        self.authorization: list[str | None] = []  # the Authorization header of each request
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def _reply(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                stub.requests.append((self.command, self.path, self.rfile.read(length)))
                stub.authorization.append(self.headers.get("Authorization"))
                self.send_response(stub.status)
                self.send_header("Content-Type", "application/vnd.schemaregistry.v1+json")
                self.end_headers()
                self.wfile.write(stub.body)

            do_GET = do_POST = _reply  # http.server looks handlers up by these names

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - the base class's signature
                pass

        self.server = HTTPServer(("127.0.0.1", free_port()), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def stub_registry() -> Iterator[list[Stub]]:
    made: list[Stub] = []
    yield made
    for stub in made:
        stub.close()


def registry_replying(made: list[Stub], status: int, body: object | bytes) -> tuple[SchemaRegistry, Stub]:
    stub = Stub(status, body if isinstance(body, bytes) else json.dumps(body).encode())
    made.append(stub)
    return SchemaRegistry(stub.url + "/"), stub


def test_subjects_are_named_after_the_topic() -> None:
    assert subject_for("audio-commands") == "audio-commands-value"


def test_the_url_loses_its_trailing_slash() -> None:
    assert SchemaRegistry("http://registry:8081/").url == "http://registry:8081"


def test_register_posts_the_json_schema_and_returns_the_id(stub_registry: list[Stub]) -> None:
    registry, stub = registry_replying(stub_registry, 200, {"id": 7})
    assert registry.register("pings", Ping) == 7
    method, path, body = stub.requests[0]
    assert (method, path) == ("POST", "/subjects/pings-value/versions")
    sent = json.loads(body)
    assert sent["schemaType"] == "JSON"
    assert json.loads(sent["schema"])["title"] == "Ping"


def test_register_refuses_a_reply_without_an_id(stub_registry: list[Stub]) -> None:
    registry, _ = registry_replying(stub_registry, 200, {"version": 1})
    with pytest.raises(SchemaRegistryError, match="gave no id for pings"):
        registry.register("pings", Ping)


def test_register_refuses_an_id_that_is_not_a_number(stub_registry: list[Stub]) -> None:
    registry, _ = registry_replying(stub_registry, 200, {"id": "7"})
    with pytest.raises(SchemaRegistryError, match="gave no id"):
        registry.register("pings", Ping)


def test_a_reply_that_is_not_an_object_is_an_error(stub_registry: list[Stub]) -> None:
    registry, _ = registry_replying(stub_registry, 200, [1, 2])
    with pytest.raises(SchemaRegistryError, match="returned list, not an object"):
        registry.register("pings", Ping)


def test_a_reply_that_is_not_json_is_an_error(stub_registry: list[Stub]) -> None:
    registry, _ = registry_replying(stub_registry, 200, b"<html>")
    with pytest.raises(SchemaRegistryError, match="POST /subjects/pings-value/versions failed"):
        registry.register("pings", Ping)


def test_a_refusal_is_an_error(stub_registry: list[Stub]) -> None:
    registry, _ = registry_replying(stub_registry, 409, {"error_code": 409})
    with pytest.raises(SchemaRegistryError, match="failed"):
        registry.register("pings", Ping)


def test_an_unreachable_registry_is_an_error() -> None:
    with pytest.raises(SchemaRegistryError, match="failed"):
        SchemaRegistry(f"http://127.0.0.1:{free_port()}", timeout=1).schema_text(1)


def test_schema_text_refuses_a_reply_without_the_schema(stub_registry: list[Stub]) -> None:
    registry, stub = registry_replying(stub_registry, 200, {"schemaType": "JSON"})
    with pytest.raises(SchemaRegistryError, match="has no schema 3"):
        registry.schema_text(3)
    assert stub.requests[0][:2] == ("GET", "/schemas/ids/3")


def test_schema_text_of_an_id_the_real_registry_does_not_have(schema_registry_url: str) -> None:
    with pytest.raises(SchemaRegistryError, match="failed"):
        SchemaRegistry(schema_registry_url).schema_text(987654321)


def test_the_client_trusts_the_ca_named_by_the_environment_for_https(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The registry is HTTPS with the certificate of ops/redpanda-tls.sh: the client verifies it against REDPANDA_TLS_CA."""
    folder = tmp_path / "tls"
    subprocess.run([str(ROOT / "ops" / "redpanda-tls.sh"), str(folder)], check=True, capture_output=True)  # noqa: S603
    body = json.dumps({"schema": "{}"}).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.schemaregistry.v1+json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - the base class's signature
            pass

    server = HTTPServer(("127.0.0.1", free_port()), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(folder / "broker.pem", folder / "broker.key")
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        registry = SchemaRegistry(f"https://127.0.0.1:{server.server_port}")
        monkeypatch.delenv("REDPANDA_TLS_CA", raising=False)
        with pytest.raises(SchemaRegistryError):  # a certificate nobody vouches for is refused
            registry.schema_text(1)
        monkeypatch.setenv("REDPANDA_TLS_CA", str(folder / "ca.pem"))
        assert registry.schema_text(1) == "{}"
    finally:
        server.shutdown()
        server.server_close()
