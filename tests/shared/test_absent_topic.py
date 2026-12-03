"""absent_topic: a name no other test (or earlier run on the same broker) can have made, and gone again afterwards.

Every suite in a full run shares one Redpanda, which creates a topic on first use. A fixed "missing" name therefore
leaks: one suite subscribing to it creates it, and another suite's "that topic doesn't exist" test then finds it.
"""

from collections.abc import Iterator

import pytest
from kafka import KafkaAdminClient
from kafka.admin import NewTopic

from shared.testing.servers import absent_topic
from shared.utils.redpanda import kafka_auth_settings


@pytest.fixture
def admin(redpanda: str) -> Iterator[KafkaAdminClient]:
    client = KafkaAdminClient(bootstrap_servers=redpanda.split(","), **kafka_auth_settings())
    yield client
    client.close()


def test_each_absent_topic_is_a_name_of_its_own(admin: KafkaAdminClient) -> None:
    with absent_topic(admin) as first, absent_topic(admin) as second:
        assert first != second
        assert first not in admin.list_topics()


def test_a_topic_made_under_an_absent_name_is_gone_afterwards(admin: KafkaAdminClient) -> None:
    with absent_topic(admin) as name:
        admin.create_topics([NewTopic(name=name, num_partitions=1, replication_factor=1)])  # as a broker's auto-create does

    assert name not in admin.list_topics()
