"""scripts/kafka_ready.py against the real Redpanda the test servers start (shared/testing/servers.py)."""

from scripts.kafka_ready import kafka_answers
from shared.testing.servers import RedpandaServer


def test_the_real_redpanda_is_ready_over_tls(redpanda_server: RedpandaServer) -> None:
    host, _, port = redpanda_server.brokers.rpartition(":")
    assert redpanda_server.ca_file
    assert kafka_answers(host, int(port), ca_file=redpanda_server.ca_file)


def test_the_real_redpandas_tls_listener_does_not_answer_a_plain_probe(redpanda_server: RedpandaServer) -> None:
    host, _, port = redpanda_server.brokers.rpartition(":")
    assert not kafka_answers(host, int(port))
