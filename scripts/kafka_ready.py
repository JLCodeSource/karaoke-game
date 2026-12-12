"""Whether a Kafka broker answers on HOST:PORT, for scripts/test-changed.sh to wait on before the e2e tests start.

    python3 scripts/kafka_ready.py localhost:19092     exits 0 when the broker answers, 1 when it does not

The Kafka listener is TLS: REDPANDA_TLS_CA names the CA file to trust (without it the probe is plain TCP).

A plain TCP connect is not enough: Docker's port mapping accepts connections before the broker behind it listens. So this
sends an ApiVersions request (the first thing every Kafka client sends) and checks the answer is for that request and
carries no error. It uses the standard library only, as the script runs with the system python3.
"""

import os
import socket
import ssl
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


def connect(host: str, port: int, timeout: float, ca_file: str | None) -> socket.socket:
    """A connection to HOST:PORT; with CA_FILE it is TLS, and the certificate must be signed by that CA and name HOST."""
    conn = socket.create_connection((host, port), timeout=timeout)
    if not ca_file:
        return conn
    try:
        context = ssl.create_default_context(cafile=ca_file)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        return context.wrap_socket(conn, server_hostname=host)
    except OSError:
        conn.close()
        raise


def kafka_answers(host: str, port: int, timeout: float = 2.0, ca_file: str | None = None) -> bool:
    """True when the broker at HOST:PORT answers an ApiVersions request, within TIMEOUT seconds, without an error."""
    try:
        with connect(host, port, timeout, ca_file) as conn:
            conn.sendall(api_versions_request())
            head = b""
            while len(head) < ANSWER_HEAD.size:
                chunk = conn.recv(ANSWER_HEAD.size - len(head))
                if not chunk:
                    return False
                head += chunk
    except OSError:  # refused, reset, no answer in time, or a TLS handshake that failed (ssl.SSLError is an OSError)
        return False
    _size, correlation, error = ANSWER_HEAD.unpack(head)
    return bool(correlation == CORRELATION_ID and error == 0)


def main(argv: list[str]) -> int:
    host, _, port = argv[1].rpartition(":")
    return 0 if kafka_answers(host, int(port), ca_file=os.getenv("REDPANDA_TLS_CA") or None) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
