"""The Redpanda client keeps only what the services use: no cluster or topic inspection, no batch send.

get_cluster_info, get_topic_info and send_messages_batch had no caller outside their own tests, and the cluster view
leaned on kafka-python internals (``admin._manager``) to work around a KeyError in describe_cluster().
"""

import pytest

from shared.utils import redpanda

REMOVED_METHODS = (
    "get_cluster_info",
    "get_topic_info",
    "send_messages_batch",
    "_describe_cluster",
    "_cluster_metadata_fallback",
)
REMOVED_TYPES = ("ClusterInfo", "BrokerInfo", "TopicInfo", "PartitionInfo")


@pytest.mark.parametrize("name", REMOVED_METHODS)
def test_unused_client_method_is_removed(name: str) -> None:
    assert not hasattr(redpanda.RedpandaClient, name)


@pytest.mark.parametrize("name", REMOVED_TYPES)
def test_unused_result_type_is_removed(name: str) -> None:
    assert not hasattr(redpanda, name)
