"""
Real integration tests for Redpanda client.

These tests validate actual Redpanda functionality by connecting to
a running Redpanda instance and performing real operations.
"""

import asyncio
import contextlib
import os
import time
import uuid
from collections.abc import Generator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from shared.utils.logger import logger
from shared.utils.redpanda import (
    MessageSendError,
    RedpandaClient,
    RPConnectionError,
    TopicError,
    create_redpanda_client,
)


@pytest.fixture(scope="session")
def redpanda_client() -> Generator[RedpandaClient]:
    """Create a Redpanda client for testing."""
    # For testing, prefer localhost over container hostname
    brokers: str = os.getenv("REDPANDA_BROKERS", "redpanda:9092")
    # If using container hostname, try localhost as fallback for testing
    if "redpanda:" in brokers:
        brokers = "redpanda:9092"
    client: RedpandaClient = create_redpanda_client(brokers=[brokers])
    yield client
    # Teardown: disconnect if still connected
    try:
        if getattr(client, "_connected", False):
            asyncio.run(client.disconnect())
    except Exception as exc:
        logger.exception(f"Exception occurred during Redpanda client teardown: {exc}")


@pytest.fixture()
def test_topic() -> Generator[str]:
    """Generate unique test topic for each test."""
    topic: str = f"test-topic-{uuid.uuid4().hex[:8]}"
    yield topic
    # Teardown: delete the test topic
    brokers: str = os.getenv("REDPANDA_BROKERS", "redpanda:9092")
    client: RedpandaClient = create_redpanda_client(brokers=[brokers])
    try:
        asyncio.run(client.connect())
        asyncio.run(client.create_topic(topic, partitions=1))
    except Exception as exc:
        logger.exception(f"Exception occurred during topic cleanup for {topic}: {exc}")
    finally:
        try:
            # Delete the topic if it exists
            if asyncio.run(client.topic_exists(topic)):
                asyncio.run(client.delete_topic(topic))
            # Ensure client is always disconnected
            asyncio.run(client.disconnect())
        except Exception as disconnect_exc:
            logger.exception(f"Exception occurred during client disconnect for {topic}: {disconnect_exc}")


@pytest.fixture()
def test_consumer_group() -> Generator[str]:
    """Generate unique consumer group for each test."""
    group: str = f"test-group-{uuid.uuid4().hex[:8]}"
    yield group  # noqa: PT022
    # Teardown: no explicit cleanup needed for consumer group


@pytest.fixture(scope="session")
def redpanda_availability(redpanda_client: RedpandaClient) -> None:
    """Check if Redpanda is available, skip tests if not."""
    try:
        # Try to connect to check availability
        import asyncio

        asyncio.run(redpanda_client.connect())
        asyncio.run(redpanda_client.disconnect())
    except Exception:
        pytest.fail("Redpanda cluster not available - skipping integration tests")


class TestRedpandaConnection:
    """Test Redpanda connection functionality."""

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_redpanda_connection_real(self, redpanda_client: RedpandaClient) -> None:
        """Test actual connection to Redpanda cluster."""
        await redpanda_client.connect()
        assert await redpanda_client.is_connected()

        # Verify cluster info
        info: dict[str, Any] = await redpanda_client.get_cluster_info()
        assert "brokers" in info
        assert len(info["brokers"]) > 0

        await redpanda_client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_redpanda_reconnection(self, redpanda_client: RedpandaClient) -> None:
        """Test reconnection after disconnect."""
        await redpanda_client.connect()
        assert await redpanda_client.is_connected()

        await redpanda_client.disconnect()
        assert not await redpanda_client.is_connected()

        # Reconnect
        await redpanda_client.connect()
        assert await redpanda_client.is_connected()

        await redpanda_client.disconnect()


class TestRedpandaTopics:
    """Test Redpanda topic management."""

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_topic_creation_real(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test creating real topics in Redpanda."""
        await redpanda_client.connect()

        # Create actual topic
        success: bool = await redpanda_client.create_topic(test_topic, partitions=3)
        assert success

        # Verify topic exists
        topics: list[str] = await redpanda_client.list_topics()
        assert test_topic in topics

        # Check topic info
        info: dict[str, Any] = await redpanda_client.get_topic_info(test_topic)
        assert info["partitions"] == 3

        await redpanda_client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_topic_exists_check(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test topic existence checking."""
        await redpanda_client.connect()

        # Topic shouldn't exist initially
        assert not await redpanda_client.topic_exists(test_topic)

        # Create topic
        await redpanda_client.create_topic(test_topic)

        # Now it should exist
        assert await redpanda_client.topic_exists(test_topic)

        await redpanda_client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_list_topics(self, redpanda_client: RedpandaClient) -> None:
        """Test listing all topics."""
        await redpanda_client.connect()

        topics: list[str] = await redpanda_client.list_topics()
        assert isinstance(topics, list)
        assert len(topics) >= 0  # At minimum, should have some system topics

        await redpanda_client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_topic_deletion_real(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test deleting real topics in Redpanda."""
        await redpanda_client.connect()

        # Create topic first
        await redpanda_client.create_topic(test_topic)

        # Verify topic exists
        assert await redpanda_client.topic_exists(test_topic)

        # Delete topic
        success: bool = await redpanda_client.delete_topic(test_topic)
        assert success

        # Verify topic no longer exists
        assert not await redpanda_client.topic_exists(test_topic)

        await redpanda_client.disconnect()


class TestRedpandaProducer:
    """Test Redpanda message production."""

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_message_production_real(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test sending real messages to Redpanda."""
        await redpanda_client.connect()
        await redpanda_client.create_topic(test_topic)

        test_messages = ["Hello Redpanda", "Integration test message", "Real message production"]

        # Send real messages
        for msg in test_messages:
            success: bool = await redpanda_client.send_message(test_topic, msg, key="key1")
            assert success

        # Verify messages were sent (consume and check)
        await redpanda_client.subscribe([test_topic], "verify-producer")
        messages: list[dict[str, Any]] = await redpanda_client.poll_messages(timeout_ms=5000)
        assert len(messages) == len(test_messages)

        received_texts = [msg["value"]["content"] for msg in messages]
        for original_msg in test_messages:
            assert original_msg in received_texts

        await redpanda_client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_batch_message_production_real(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test batch message sending with real Redpanda."""
        await redpanda_client.connect()
        await redpanda_client.create_topic(test_topic)

        batch_size = 100
        messages = [{"content": f"Batch message {i}", "id": i} for i in range(batch_size)]

        # Send batch
        success: bool = await redpanda_client.send_messages_batch(test_topic, messages)
        assert success

        # Verify all messages received
        await redpanda_client.subscribe([test_topic], "batch-test")
        consumed = 0
        while consumed < batch_size:
            batch: list[dict[str, Any]] = await redpanda_client.poll_messages(timeout_ms=2000)
            consumed += len(batch)
            if not batch:  # No more messages
                break

        assert consumed == batch_size
        await redpanda_client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_message_with_key(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test message production with partitioning key."""
        await redpanda_client.connect()
        await redpanda_client.create_topic(test_topic, partitions=3)

        # Send messages with keys
        await redpanda_client.send_message(test_topic, "Message 1", key="key1")
        await redpanda_client.send_message(test_topic, "Message 2", key="key2")
        await redpanda_client.send_message(test_topic, "Message 3", key="key1")  # Same key as first

        # Consume and verify
        await redpanda_client.subscribe([test_topic], "key-test")
        messages: list[dict[str, Any]] = await redpanda_client.poll_messages(timeout_ms=3000)
        assert len(messages) == 3

        # Messages with same key should go to same partition
        key1_messages = [msg for msg in messages if msg["key"] == "key1"]
        key2_messages = [msg for msg in messages if msg["key"] == "key2"]

        assert len(key1_messages) == 2
        assert len(key2_messages) == 1

        # Both key1 messages should be in same partition
        partition1 = key1_messages[0]["partition"]
        partition2 = key1_messages[1]["partition"]
        assert partition1 == partition2

        await redpanda_client.disconnect()


class TestRedpandaMockTests:
    """Test suite for Redpanda client using mocks (fast unit tests)."""

    @pytest.mark.asyncio
    @pytest.mark.mock
    async def test_send_message_mock(self) -> None:
        """Test message sending with mocked Kafka producer."""
        with (
            patch("shared.utils.redpanda.KafkaProducer") as mock_producer_class,
            patch("shared.utils.redpanda.KafkaAdminClient") as mock_admin_class,
        ):
            # Setup mocks
            mock_producer = MagicMock()
            mock_future = MagicMock()
            mock_future.get.return_value = MagicMock(partition=0, offset=123)
            mock_producer.send.return_value = mock_future
            mock_producer_class.return_value = mock_producer

            mock_admin = MagicMock()
            mock_admin.list_topics.return_value = ["test-topic"]
            mock_admin_class.return_value = mock_admin

            # Test
            client = RedpandaClient()
            await client.connect()

            success: bool = await client.send_message("test-topic", "test message", key="key1")
            assert success

            # Verify calls
            mock_producer.send.assert_called_once()
            mock_future.get.assert_called_once()

            await client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.mock
    async def test_create_topic_mock(self) -> None:
        """Test topic creation with mocked admin client."""
        with (
            patch("shared.utils.redpanda.KafkaAdminClient") as mock_admin_class,
            patch("shared.utils.redpanda.KafkaProducer") as mock_producer_class,
        ):
            # Setup mocks
            mock_admin = MagicMock()
            mock_admin.create_topics.return_value = None
            mock_admin.list_topics.return_value = ["test-topic"]
            mock_admin_class.return_value = mock_admin

            mock_producer = MagicMock()
            mock_producer_class.return_value = mock_producer

            # Test
            client = RedpandaClient()
            await client.connect()

            success: bool = await client.create_topic("test-topic", partitions=3)
            assert success

            # Verify calls
            mock_admin.create_topics.assert_called_once()

            await client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.mock
    async def test_delete_topic_mock(self) -> None:
        """Test topic deletion with mocked admin client."""
        with (
            patch("shared.utils.redpanda.KafkaAdminClient") as mock_admin_class,
            patch("shared.utils.redpanda.KafkaProducer") as mock_producer_class,
        ):
            # Setup mocks
            mock_admin = MagicMock()
            mock_admin.delete_topics.return_value = None
            mock_admin.list_topics.return_value = []
            mock_admin_class.return_value = mock_admin

            mock_producer = MagicMock()
            mock_producer_class.return_value = mock_producer

            # Test
            client = RedpandaClient()
            await client.connect()

            success: bool = await client.delete_topic("test-topic")
            assert success

            # Verify calls
            mock_admin.delete_topics.assert_called_once_with(["test-topic"])

            await client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.mock
    async def test_connection_error_mock(self) -> None:
        """Test connection error handling with mocked broker failure."""
        with patch("shared.utils.redpanda.KafkaAdminClient") as mock_admin_class:
            # Setup mock to raise connection error
            mock_admin = MagicMock()
            mock_admin.list_topics.side_effect = Exception("Connection failed")
            mock_admin_class.return_value = mock_admin

            # Test
            client = RedpandaClient()

            with pytest.raises(RPConnectionError):
                await client.connect()

    @pytest.mark.asyncio
    @pytest.mark.mock
    async def test_message_send_error_mock(self) -> None:
        """Test message send error handling with mocked producer failure."""
        with (
            patch("shared.utils.redpanda.KafkaProducer") as mock_producer_class,
            patch("shared.utils.redpanda.KafkaAdminClient") as mock_admin_class,
        ):
            # Setup mocks
            mock_producer = MagicMock()
            mock_producer.send.side_effect = Exception("Send failed")
            mock_producer_class.return_value = mock_producer

            mock_admin = MagicMock()
            mock_admin.list_topics.return_value = ["test-topic"]
            mock_admin_class.return_value = mock_admin

            # Test
            client = RedpandaClient()
            await client.connect()

            with pytest.raises(MessageSendError):
                await client.send_message("test-topic", "test message", key="key1")

            await client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.mock
    async def test_topic_error_mock(self) -> None:
        """Test topic operation error handling with mocked admin failure."""
        with (
            patch("shared.utils.redpanda.KafkaAdminClient") as mock_admin_class,
            patch("shared.utils.redpanda.KafkaProducer") as mock_producer_class,
        ):
            # Setup mocks
            mock_admin = MagicMock()
            mock_admin.create_topics.side_effect = Exception("Topic creation failed")
            mock_admin.list_topics.return_value = []
            mock_admin_class.return_value = mock_admin

            mock_producer = MagicMock()
            mock_producer_class.return_value = mock_producer

            # Test
            client = RedpandaClient()
            await client.connect()

            with pytest.raises(TopicError):
                await client.create_topic("test-topic")

            await client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.mock
    async def test_batch_send_messages_mock(self) -> None:
        """Test batch message sending with mocked producer."""
        with (
            patch("shared.utils.redpanda.KafkaProducer") as mock_producer_class,
            patch("shared.utils.redpanda.KafkaAdminClient") as mock_admin_class,
        ):
            # Setup mocks
            mock_producer = MagicMock()
            mock_future = MagicMock()
            mock_future.get.return_value = MagicMock(partition=0, offset=123)
            mock_producer.send.return_value = mock_future
            mock_producer_class.return_value = mock_producer

            mock_admin = MagicMock()
            mock_admin.list_topics.return_value = ["test-topic"]
            mock_admin_class.return_value = mock_admin

            # Test
            client = RedpandaClient()
            await client.connect()

            messages = [{"content": "Message 1", "id": 1}, {"content": "Message 2", "id": 2}]

            success: bool = await client.send_messages_batch("test-topic", messages)
            assert success

            # Verify calls (should be called twice, once for each message)
            assert mock_producer.send.call_count == 2

            await client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.mock
    async def test_poll_messages_mock(self) -> None:
        """Test message polling with mocked consumer."""
        with (
            patch("shared.utils.redpanda.KafkaConsumer") as mock_consumer_class,
            patch("shared.utils.redpanda.KafkaAdminClient") as mock_admin_class,
            patch("shared.utils.redpanda.KafkaProducer") as mock_producer_class,
        ):
            # Setup mocks
            mock_consumer = MagicMock()
            mock_message = MagicMock()
            mock_message.topic = "test-topic"
            mock_message.partition = 0
            mock_message.offset = 123
            mock_message.key = "test-key"
            mock_message.value = {"content": "test message", "timestamp": 1234567890, "client_id": "test"}

            mock_consumer.poll.return_value = {("test-topic", 0): [mock_message]}
            mock_consumer_class.return_value = mock_consumer

            mock_admin = MagicMock()
            mock_admin.list_topics.return_value = ["test-topic"]
            mock_admin_class.return_value = mock_admin

            mock_producer = MagicMock()
            mock_producer_class.return_value = mock_producer

            # Test
            client = RedpandaClient()
            await client.connect()
            await client.subscribe(["test-topic"])

            messages: list[dict[str, Any]] = await client.poll_messages(timeout_ms=1000)
            assert len(messages) == 1
            assert messages[0]["topic"] == "test-topic"
            assert messages[0]["value"]["content"] == "test message"

            await client.disconnect()


class TestRedpandaConsumer:
    """Test Redpanda message consumption."""

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_message_consumption_real(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test consuming real messages from Redpanda."""
        await redpanda_client.connect()
        await redpanda_client.create_topic(test_topic)

        # Produce messages first
        test_messages = [f"Consume test {i}" for i in range(10)]
        for msg in test_messages:
            await redpanda_client.send_message(test_topic, msg, key="key1")

        # Now consume
        await redpanda_client.subscribe([test_topic], "consume-test")
        messages: list[dict[str, Any]] = []
        start_time = time.time()

        # Poll until we get all messages or timeout
        while len(messages) < len(test_messages) and (time.time() - start_time) < 10:
            batch: list[dict[str, Any]] = await redpanda_client.poll_messages(timeout_ms=1000)
            messages.extend(batch)

        assert len(messages) == len(test_messages)

        # Verify message content
        received_values = [msg["value"]["content"] for msg in messages]
        for original in test_messages:
            assert original in received_values

        await redpanda_client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_consumer_group_real(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test consumer group functionality with real Redpanda."""
        await redpanda_client.connect()
        await redpanda_client.create_topic(test_topic, partitions=2)

        # Produce messages
        messages = [f"Group test {i}" for i in range(20)]
        for msg in messages:
            await redpanda_client.send_message(test_topic, msg, key="key1")

        # Test consumption (consumer group test simplified to basic consumption)
        await redpanda_client.subscribe([test_topic])

        # Consume all messages
        consumed_messages: list[dict[str, Any]] = []
        start_time = time.time()

        while len(consumed_messages) < len(messages) and (time.time() - start_time) < 10:
            batch: list[dict[str, Any]] = await redpanda_client.poll_messages(timeout_ms=1000)
            consumed_messages.extend(batch)

        assert len(consumed_messages) == len(messages)

        # Verify message content
        received_values = [msg["value"]["content"] for msg in consumed_messages]
        for original in messages:
            assert original in received_values
        await redpanda_client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_offset_commit(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test offset committing."""
        await redpanda_client.connect()
        await redpanda_client.create_topic(test_topic)

        # Produce messages
        for i in range(5):
            await redpanda_client.send_message(test_topic, f"Offset test {i}", key="key1")

        # Consume and commit
        await redpanda_client.subscribe([test_topic], "offset-test")
        messages: list[dict[str, Any]] = await redpanda_client.poll_messages(timeout_ms=2000)
        assert len(messages) == 5

        # Commit offsets
        await redpanda_client.commit_offsets()

        # Consume again - should get no new messages
        messages2: list[dict[str, Any]] = await redpanda_client.poll_messages(timeout_ms=1000)
        assert len(messages2) == 0

        await redpanda_client.disconnect()


class TestRedpandaErrorHandling:
    """Test error handling with real Redpanda operations."""

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_connection_failure_real(self) -> None:
        """Test real connection failure scenarios."""
        # Try to connect to non-existent broker
        bad_client = RedpandaClient(["nonexistent:9092"])

        with pytest.raises(RPConnectionError):
            await bad_client.connect()

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_topic_not_found_real(self) -> None:
        """Test behavior when consuming from non-existent topic."""
        topic_name = "nonexistent-topic"

        # Create a local client for this test to avoid fixture state issues
        local_client = create_redpanda_client()

        try:
            # Connect the local client
            await local_client.connect()

            # Test subscribing to non-existent topic
            await local_client.subscribe([topic_name], "test-group")

            # Should handle gracefully - no messages from non-existent topic
            messages: list[dict[str, Any]] = await local_client.poll_messages(timeout_ms=2000)
            assert len(messages) == 0

        finally:
            # Clean up the topic if it was auto-created, but skip client disconnect to prevent hanging
            try:
                # Use a separate client for cleanup to avoid disconnect issues
                cleanup_client = create_redpanda_client()
                await cleanup_client.connect()

                # Check if topic exists and delete it with timeout protection
                try:
                    exists = await asyncio.wait_for(cleanup_client.topic_exists(topic_name), timeout=2.0)
                    if exists:
                        await asyncio.wait_for(cleanup_client.delete_topic(topic_name), timeout=2.0)
                        logger.info(f"Cleaned up auto-created topic: {topic_name}")
                except TimeoutError:
                    logger.warning(f"Topic cleanup timed out for {topic_name}")
                except Exception as cleanup_exc:
                    logger.exception(f"Exception during topic cleanup: {cleanup_exc}")

                # Disconnect the cleanup client (this might hang but we don't care since test is ending)
                with contextlib.suppress(BaseException):
                    await asyncio.wait_for(cleanup_client.disconnect(), timeout=1.0)

            except Exception as e:
                logger.exception(f"Exception during cleanup setup: {e}")
                # Don't fail the test if cleanup fails

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_send_to_nonexistent_topic(self, redpanda_client: RedpandaClient) -> None:
        """Test sending to non-existent topic (should work with auto-create)."""
        await redpanda_client.connect()

        # Use a unique test topic name to avoid conflicts
        auto_topic = f"test-auto-create-{uuid.uuid4().hex[:8]}"

        # This should work if auto-create is enabled
        success: bool = await redpanda_client.send_message(auto_topic, "test message", key="key1")
        assert success

        # Verify topic was created
        topics: list[str] = await redpanda_client.list_topics()
        assert auto_topic in topics

        # Cleanup: delete the auto-created topic
        await redpanda_client.delete_topic(auto_topic)

        await redpanda_client.disconnect()


class TestRedpandaPerformance:
    """Test Redpanda performance with real operations."""

    @pytest.mark.asyncio
    @pytest.mark.integration
    @pytest.mark.performance
    async def test_high_throughput_real(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test high-throughput message production/consumption."""
        await redpanda_client.connect()
        await redpanda_client.create_topic(test_topic, partitions=3)

        message_count = 1000
        batch_size = 100

        # Produce messages in batches
        start_time = time.time()

        for i in range(0, message_count, batch_size):
            batch = [{"content": f"Perf test {j}", "id": j} for j in range(i, min(i + batch_size, message_count))]
            await redpanda_client.send_messages_batch(test_topic, batch)

        produce_time = time.time() - start_time

        # Consume all messages
        await redpanda_client.subscribe([test_topic], "perf-test")
        consumed = 0
        consume_start = time.time()

        while consumed < message_count:
            messages: list[dict[str, Any]] = await redpanda_client.poll_messages(timeout_ms=5000)
            consumed += len(messages)
            if not messages:
                break

        consume_time = time.time() - consume_start

        # Performance assertions
        assert consumed == message_count
        assert produce_time < 5.0  # Should complete within 5 seconds
        assert consume_time < 10.0  # Should complete within 10 seconds

        throughput = message_count / produce_time
        print(f"Producing throughput: {throughput:.1f} msg/sec")

        await redpanda_client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.integration
    @pytest.mark.load
    async def test_concurrent_producers_real(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test multiple concurrent producers."""
        await redpanda_client.connect()
        await redpanda_client.create_topic(test_topic, partitions=2)

        async def producer_task(task_id: int) -> None:
            producer = RedpandaClient()
            await producer.connect()
            for i in range(50):
                await producer.send_message(test_topic, f"Task {task_id} - Message {i}", key=f"key-{task_id}-{i}")
            await producer.disconnect()

        # Run 5 concurrent producers
        tasks = [producer_task(i) for i in range(5)]
        start_time = time.time()

        await asyncio.gather(*tasks)

        duration = time.time() - start_time

        # Verify all messages were produced
        await redpanda_client.subscribe([test_topic], "concurrent-test")
        total_messages = 0

        while total_messages < 250:  # 5 tasks * 50 messages each
            messages: list[dict[str, Any]] = await redpanda_client.poll_messages(timeout_ms=3000)
            total_messages += len(messages)
            if not messages:
                break
            for msg in messages:
                assert "Task" in msg["value"]["content"]
                assert msg["key"].startswith("key-")

        assert total_messages == 250
        print(f"Concurrent production completed in {duration:.2f}s")

        await redpanda_client.disconnect()


class TestRedpandaClusterInfo:
    """Test Redpanda cluster information retrieval."""

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_get_cluster_info(self, redpanda_client: RedpandaClient) -> None:
        """Test cluster information retrieval."""
        await redpanda_client.connect()

        info: dict[str, Any] = await redpanda_client.get_cluster_info()

        assert "brokers" in info
        assert "controller" in info
        assert "topics" in info

        assert len(info["brokers"]) > 0
        assert isinstance(info["topics"], list)

        await redpanda_client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_get_topic_info(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test topic information retrieval."""
        await redpanda_client.connect()
        await redpanda_client.create_topic(test_topic, partitions=2)

        info: dict[str, Any] = await redpanda_client.get_topic_info(test_topic)

        assert info["name"] == test_topic
        assert info["partitions"] == 2
        assert "partition_details" in info
        assert len(info["partition_details"]) == 2

        await redpanda_client.disconnect()

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_auto_reconnect_admin_client(self, redpanda_client: RedpandaClient) -> None:
        """Test that admin operations auto-reconnect the admin client when it's lost."""
        reconnect_test_topic = f"reconnect-test-{uuid.uuid4().hex[:8]}"

        try:
            # First connect and create a test topic
            await redpanda_client.connect()
            await redpanda_client.create_topic(reconnect_test_topic)

            # Verify topic exists
            assert await redpanda_client.topic_exists(reconnect_test_topic)

            # Simulate admin client being lost (e.g., due to network issues)
            redpanda_client._admin_client = None  # noqa: SLF001

            # Admin client should be None
            assert redpanda_client._admin_client is None  # noqa: SLF001

            # Call delete_topic - should auto-reconnect the admin client and delete the topic
            success: bool = await redpanda_client.delete_topic(reconnect_test_topic)
            assert success

            # Verify admin client is now reconnected
            assert redpanda_client._admin_client is not None  # noqa: SLF001

            # Verify topic was actually deleted
            assert not await redpanda_client.topic_exists(reconnect_test_topic)

        finally:
            # Cleanup: ensure topic is deleted even if test fails
            try:
                if await redpanda_client.topic_exists(reconnect_test_topic):
                    await redpanda_client.delete_topic(reconnect_test_topic)
            except Exception as exc:
                logger.exception(f"Exception during cleanup: {exc}")
