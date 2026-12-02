"""Whether a Kafka broker answers on HOST:PORT, for scripts/test-changed.sh to wait on before the e2e tests start.

    python3 scripts/kafka_ready.py localhost:19092     exits 0 when the broker answers, 1 when it does not

A plain TCP connect is not enough: Docker's port mapping accepts connections before the broker behind it listens. So this
sends an ApiVersions request (the first thing every Kafka client sends) and checks the answer is for that request and
carries no error. It uses the standard library only, as the script runs with the system python3.
"""

import socket
import struct
import sys

API_VERSIONS = 18
CORRELATION_ID = 1
CLIENT_ID = b"kafka_ready"
ANSWER_HEAD = struct.Struct(">iih")  # size, correlation id, error code


def api_versions_request() -> bytes:
    """ApiVersions v0 (api key 18): the request header only, which has no body."""
    header = struct.pack(">hhih", API_VERSIONS, 0, CORRELATION_ID, len(CLIENT_ID)) + CLIENT_ID
    return struct.pack(">i", len(header)) + header


def kafka_answers(host: str, port: int, timeout: float = 2.0, ca_file: str | None = None) -> bool:  # noqa: ARG001 - stub
    """True when the broker at HOST:PORT answers an ApiVersions request, within TIMEOUT seconds, without an error."""
    try:
        with socket.create_connection((host, port), timeout=timeout) as conn:
            conn.sendall(api_versions_request())
            head = b""
            while len(head) < ANSWER_HEAD.size:
                chunk = conn.recv(ANSWER_HEAD.size - len(head))
                if not chunk:
                    return False
                head += chunk
    except OSError:  # refused, reset, or no answer in time
        return False
    _size, correlation, error = ANSWER_HEAD.unpack(head)
    return bool(correlation == CORRELATION_ID and error == 0)


def main(argv: list[str]) -> int:
    host, _, port = argv[1].rpartition(":")
    return 0 if kafka_answers(host, int(port)) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
