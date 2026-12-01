"""Whether a Kafka broker answers on HOST:PORT, for scripts/test-changed.sh to wait on before the e2e tests start."""

import sys


def kafka_answers(host: str, port: int, timeout: float = 2.0) -> bool:
    del host, port, timeout  # stub: the test fails first
    return False


def main(argv: list[str]) -> int:
    host, _, port = argv[1].rpartition(":")
    return 0 if kafka_answers(host, int(port)) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
