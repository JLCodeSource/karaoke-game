"""scripts/kafka_ready.py against the real Redpanda the test servers start (shared/testing/servers.py)."""

from scripts.kafka_ready import kafka_answers


def test_the_real_redpanda_is_ready(redpanda: str) -> None:
    host, _, port = redpanda.rpartition(":")
    assert kafka_answers(host, int(port))
