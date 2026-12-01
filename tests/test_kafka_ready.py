"""scripts/kafka_ready.py: a broker counts as ready when it answers a Kafka ApiVersions request on its port."""

import socket
import struct
import threading
from collections.abc import Callable, Iterator

import pytest

from scripts.kafka_ready import kafka_answers, main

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

    def serve(handler: Callable[[bytes], bytes | None]) -> int:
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
                    size = struct.unpack(">i", conn.recv(4))[0]
                    request = conn.recv(size)
                    answer = handler(struct.pack(">i", size) + request)
                    if answer is not None:
                        conn.sendall(answer)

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
