"""scripts/kafka_ready.py: a broker counts as ready when it answers a Kafka ApiVersions request on its port."""

import socket
import ssl
import struct
import subprocess
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from scripts.kafka_ready import kafka_answers, main
from tests.compose_support import ROOT

API_VERSIONS = 18
NO_ERROR = 0


def reply(request: bytes, error: int = NO_ERROR, correlation: int | None = None) -> bytes:
    """A broker's ApiVersions v0 answer to REQUEST: its correlation id, an error code, and an empty list of APIs."""
    sent_correlation = struct.unpack(">i", request[8:12])[0] if correlation is None else correlation
    body = struct.pack(">ihi", sent_correlation, error, 0)
    return struct.pack(">i", len(body)) + body


@pytest.fixture
def broker() -> Iterator[Callable[[Callable[[bytes], bytes | None]], int]]:
    """Start a server on a new port whose HANDLER maps each request to its answer (None: just close); returns the port."""
    listeners: list[socket.socket] = []

    def serve(handler: Callable[[bytes], bytes | None], tls: ssl.SSLContext | None = None) -> int:
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listeners.append(listener)

        def loop() -> None:
            while True:
                try:
                    conn, _ = listener.accept()
                except OSError:
                    return
                with conn:
                    try:
                        with tls.wrap_socket(conn, server_side=True) if tls else conn as stream:
                            size = struct.unpack(">i", stream.recv(4))[0]
                            request = stream.recv(size)
                            answer = handler(struct.pack(">i", size) + request)
                            if answer is not None:
                                stream.sendall(answer)
                    except (ssl.SSLError, OSError, struct.error):  # a client that fails the handshake or sends junk
                        continue

        threading.Thread(target=loop, daemon=True).start()
        return int(listener.getsockname()[1])

    yield serve
    for listener in listeners:
        listener.close()


def test_a_broker_that_answers_api_versions_is_ready(broker: Callable[[Callable[[bytes], bytes | None]], int]) -> None:
    port = broker(reply)
    assert kafka_answers("127.0.0.1", port)


def test_the_probe_sends_an_api_versions_request(broker: Callable[[Callable[[bytes], bytes | None]], int]) -> None:
    seen: list[bytes] = []

    def record(request: bytes) -> bytes:
        seen.append(request)
        return reply(request)

    assert kafka_answers("127.0.0.1", broker(record))
    assert struct.unpack(">h", seen[0][4:6])[0] == API_VERSIONS


def test_a_port_nothing_listens_on_is_not_ready() -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    assert not kafka_answers("127.0.0.1", port)


def test_a_listener_that_closes_without_answering_is_not_ready(
    broker: Callable[[Callable[[bytes], bytes | None]], int],
) -> None:
    assert not kafka_answers("127.0.0.1", broker(lambda _request: None))


def test_a_broker_that_answers_with_an_error_code_is_not_ready(
    broker: Callable[[Callable[[bytes], bytes | None]], int],
) -> None:
    assert not kafka_answers("127.0.0.1", broker(lambda request: reply(request, error=35)))


def test_a_reply_to_some_other_request_is_not_ready(broker: Callable[[Callable[[bytes], bytes | None]], int]) -> None:
    assert not kafka_answers("127.0.0.1", broker(lambda request: reply(request, correlation=999)))


def test_a_reply_that_stops_short_is_not_ready(broker: Callable[[Callable[[bytes], bytes | None]], int]) -> None:
    assert not kafka_answers("127.0.0.1", broker(lambda request: reply(request)[:6]))


def test_the_command_exits_0_for_a_ready_broker_and_1_otherwise(
    broker: Callable[[Callable[[bytes], bytes | None]], int],
) -> None:
    assert main(["kafka_ready.py", f"127.0.0.1:{broker(reply)}"]) == 0
    assert main(["kafka_ready.py", f"127.0.0.1:{broker(lambda _request: None)}"]) == 1


# TLS: the broker's Kafka listener is TLS, so the probe trusts the stack's CA (REDPANDA_TLS_CA) -------------------------


def make_certificate(folder: Path) -> None:
    """ca.pem, broker.pem and broker.key in FOLDER, from the one-off script."""
    subprocess.run([str(ROOT / "ops" / "redpanda-tls.sh"), str(folder)], check=True, capture_output=True)  # noqa: S603


def server_context(folder: Path) -> ssl.SSLContext:
    """A TLS server's context with a new certificate in FOLDER, whose CA is FOLDER/ca.pem."""
    make_certificate(folder)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / "broker.pem", folder / "broker.key")
    return context


@pytest.fixture
def tls_broker(tmp_path: Path, broker: Callable[..., int]) -> tuple[int, str]:
    """A broker that answers ApiVersions inside TLS, with a certificate from ops/redpanda-tls.sh; (port, its CA file)."""
    context = server_context(tmp_path)
    return broker(reply, tls=context), str(tmp_path / "ca.pem")


def test_a_tls_broker_is_ready_when_its_ca_is_trusted(tls_broker: tuple[int, str]) -> None:
    port, ca_file = tls_broker
    assert kafka_answers("127.0.0.1", port, ca_file=ca_file)


def test_a_tls_broker_is_not_ready_to_a_plain_probe(tls_broker: tuple[int, str]) -> None:
    assert not kafka_answers("127.0.0.1", tls_broker[0])


def test_a_tls_broker_whose_certificate_is_signed_by_another_ca_is_not_ready(
    tls_broker: tuple[int, str], tmp_path: Path
) -> None:
    other = tmp_path / "other"
    make_certificate(other)
    assert not kafka_answers("127.0.0.1", tls_broker[0], ca_file=str(other / "ca.pem"))


def test_the_command_reads_the_ca_from_the_environment(tls_broker: tuple[int, str], monkeypatch: pytest.MonkeyPatch) -> None:
    port, ca_file = tls_broker
    monkeypatch.delenv("REDPANDA_TLS_CA", raising=False)
    assert main(["kafka_ready.py", f"127.0.0.1:{port}"]) == 1
    monkeypatch.setenv("REDPANDA_TLS_CA", ca_file)
    assert main(["kafka_ready.py", f"127.0.0.1:{port}"]) == 0


def test_a_broker_that_offers_nothing_newer_than_tls_1_1_is_not_ready(
    tmp_path: Path, broker: Callable[..., int], monkeypatch: pytest.MonkeyPatch
) -> None:
    old_server = server_context(tmp_path)
    old_server.set_ciphers("DEFAULT:@SECLEVEL=0")  # OpenSSL 3 will not offer TLS 1.1 otherwise
    old_server.minimum_version = old_server.maximum_version = ssl.TLSVersion.TLSv1_1
    make_context = ssl.create_default_context

    def lenient(cafile: str) -> ssl.SSLContext:
        """A default context as an older Python or a lax system policy would hand it out: it accepts TLS 1.0."""
        context = make_context(cafile=cafile)
        context.set_ciphers("DEFAULT:@SECLEVEL=0")
        context.minimum_version = ssl.TLSVersion.TLSv1
        return context

    monkeypatch.setattr(ssl, "create_default_context", lenient)
    assert not kafka_answers("127.0.0.1", broker(reply, tls=old_server), ca_file=str(tmp_path / "ca.pem"))
