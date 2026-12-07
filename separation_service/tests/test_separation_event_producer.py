from unittest.mock import patch

import pytest

from separation_event_producer import SeparationEventProducer
from shared.schemas.separated_event import SeparatedEvent, SeparatedEventStatus
from shared.utils.redpanda import MessageSendError, RedpandaClient, message_payload


class TestSeparationEventProducer:
    """Test cases for SeparationEventProducer."""

    def test_init_with_client_and_topic(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test producer initialization with client and topic."""
        producer = SeparationEventProducer(client=redpanda_client, topic=test_topic)

        assert producer.client == redpanda_client
        assert producer.topic == test_topic

    def test_init_with_client_no_topic(self, redpanda_client: RedpandaClient) -> None:
        """Test producer initialization with client but no topic."""
        producer = SeparationEventProducer(client=redpanda_client)

        assert producer.client == redpanda_client
        assert producer.topic is None

    def test_init_no_client_no_topic(self) -> None:
        """Test producer initialization without client or topic."""
        producer = SeparationEventProducer()

        assert isinstance(producer.client, RedpandaClient)
        assert producer.topic is None

    @pytest.mark.asyncio
    async def test_connect_success(self, redpanda_client: RedpandaClient) -> None:
        """Test successful connection."""
        producer = SeparationEventProducer(client=redpanda_client)

        # Ensure disconnected first
        if await redpanda_client.is_connected():
            await redpanda_client.disconnect()

        await producer.connect()

        assert await redpanda_client.is_connected()

    @pytest.mark.asyncio
    async def test_connect_already_connected(self, redpanda_client: RedpandaClient) -> None:
        """Test connecting when already connected."""
        producer = SeparationEventProducer(client=redpanda_client)

        # Ensure connected first
        if not await redpanda_client.is_connected():
            await redpanda_client.connect()

        await producer.connect()

        assert await redpanda_client.is_connected()

    @pytest.mark.asyncio
    async def test_disconnect_success(self, redpanda_client: RedpandaClient) -> None:
        """Test successful disconnection."""
        producer = SeparationEventProducer(client=redpanda_client)

        # Ensure connected first
        if not await redpanda_client.is_connected():
            await redpanda_client.connect()

        await producer.disconnect()

        assert not await redpanda_client.is_connected()

    @pytest.mark.asyncio
    async def test_disconnect_already_disconnected(self, redpanda_client: RedpandaClient) -> None:
        """Test disconnecting when already disconnected."""
        producer = SeparationEventProducer(client=redpanda_client)

        # Ensure disconnected first
        if await redpanda_client.is_connected():
            await redpanda_client.disconnect()

        await producer.disconnect()

        assert not await redpanda_client.is_connected()

    @pytest.mark.asyncio
    async def test_send_event_success(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test successful event sending."""
        producer = SeparationEventProducer(client=redpanda_client, topic=test_topic)

        event = SeparatedEvent(
            song_id="test-song", user_id="test-user", status=SeparatedEventStatus.COMPLETE, request_id="test-request"
        )

        result = await producer.send(topic=test_topic, event=event, key="test-key")

        assert result is True

    @pytest.mark.asyncio
    async def test_send_event_with_default_topic(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test sending event with default topic."""
        producer = SeparationEventProducer(client=redpanda_client, topic=test_topic)

        event = SeparatedEvent(
            song_id="test-song", user_id="test-user", status=SeparatedEventStatus.PROCESSING, request_id="test-request"
        )

        result = await producer.send(None, event)  # Use default topic

        assert result is True

    @pytest.mark.asyncio
    async def test_send_event_no_topic_specified(self) -> None:
        """Test sending event when no topic is specified."""
        producer = SeparationEventProducer()  # No topic

        event = SeparatedEvent(
            song_id="test-song", user_id="test-user", status=SeparatedEventStatus.ERROR, request_id="test-request"
        )

        result = await producer.send(None, event)  # No topic specified

        assert result is False

    @pytest.mark.asyncio
    async def test_send_none_event(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test sending None event."""
        producer = SeparationEventProducer(client=redpanda_client, topic=test_topic)

        result = await producer.send(test_topic, None)

        assert result is False

    @pytest.mark.asyncio
    async def test_send_event_connection_error(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test sending event with connection error."""
        producer = SeparationEventProducer(client=redpanda_client, topic=test_topic)

        event = SeparatedEvent(
            song_id="test-song", user_id="test-user", status=SeparatedEventStatus.PENDING, request_id="test-request"
        )

        # Mock the client's send_message method to raise an exception
        with patch.object(redpanda_client, "send_message", side_effect=MessageSendError("Connection failed")):
            result = await producer.send(test_topic, event)

        # Should return False due to connection error
        assert result is False

    @pytest.mark.asyncio
    async def test_create_topic_success(self, redpanda_client: RedpandaClient) -> None:
        """Test successful topic creation."""
        try:
            producer = SeparationEventProducer(client=redpanda_client)

            result = await producer.create_topic("test-new-topic", 1, 1)

            assert result is True
        finally:
            await redpanda_client.delete_topic("test-new-topic")

    @pytest.mark.asyncio
    async def test_create_topic_with_partitions_and_replication(self, redpanda_client: RedpandaClient) -> None:
        """Test topic creation with custom partitions and replication."""
        try:
            producer = SeparationEventProducer(client=redpanda_client)

            result = await producer.create_topic("test-partitioned-topic", 3, 1)

            assert result is True
        finally:
            await redpanda_client.delete_topic("test-partitioned-topic")

    @pytest.mark.asyncio
    async def test_delete_topic_success(self, redpanda_client: RedpandaClient) -> None:
        """Test successful topic deletion."""
        producer = SeparationEventProducer(client=redpanda_client)

        test_topic = "test-topic-to-delete"

        # First create the topic
        await producer.create_topic(test_topic)

        # Then delete it
        result = await producer.delete_topic(test_topic)

        assert result is True

    @pytest.mark.asyncio
    async def test_delete_topic_nonexistent(self, redpanda_client: RedpandaClient, missing_topic: str) -> None:
        """Test deleting non-existent topic."""
        from shared.utils.redpanda import TopicError

        producer = SeparationEventProducer(client=redpanda_client)

        # Should raise TopicError when trying to delete non-existent topic
        with pytest.raises(TopicError, match="Topic deletion failed"):
            await producer.delete_topic(missing_topic)

    @pytest.mark.asyncio
    async def test_topic_exists_true(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test checking if existing topic exists."""
        producer = SeparationEventProducer(client=redpanda_client)

        result = await producer.topic_exists(test_topic)

        assert result is True

    @pytest.mark.asyncio
    async def test_topic_exists_false(self, redpanda_client: RedpandaClient) -> None:
        """Test checking if non-existent topic exists."""
        producer = SeparationEventProducer(client=redpanda_client)

        result = await producer.topic_exists("nonexistent-topic-12345")

        assert result is False

    @pytest.mark.asyncio
    async def test_send_event_json_serialization(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test that event is properly serialized to JSON."""
        producer = SeparationEventProducer(client=redpanda_client, topic=test_topic)

        event = SeparatedEvent(
            song_id="test-song-json",
            user_id="test-user-json",
            status=SeparatedEventStatus.COMPLETE,
            error=None,
            request_id="test-request-json",
            version="1.0",
        )

        result = await producer.send(test_topic, event)

        assert result is True

        # Verify the event was sent by checking if we can consume it
        await redpanda_client.subscribe([test_topic])
        messages = await redpanda_client.poll_messages(timeout_ms=1000)

        assert len(messages) >= 1

        # Parse the message to verify JSON structure
        message_data = message_payload(messages[0])
        assert message_data is not None
        assert message_data["song_id"] == "test-song-json"
        assert message_data["user_id"] == "test-user-json"
        assert message_data["status"] == "complete"
        assert message_data["request_id"] == "test-request-json"

    @pytest.mark.asyncio
    async def test_multiple_events_workflow(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test sending multiple events in sequence."""
        producer = SeparationEventProducer(client=redpanda_client, topic=test_topic)

        events = [
            SeparatedEvent(song_id="song1", status=SeparatedEventStatus.PENDING, request_id="req1"),
            SeparatedEvent(song_id="song2", status=SeparatedEventStatus.PROCESSING, request_id="req2"),
            SeparatedEvent(song_id="song3", status=SeparatedEventStatus.COMPLETE, request_id="req3"),
        ]

        # Send all events
        for event in events:
            result = await producer.send(test_topic, event)
            assert result is True

        # Verify all events were sent
        await redpanda_client.subscribe([test_topic])
        messages = await redpanda_client.poll_messages(timeout_ms=1000)

        assert len(messages) >= 3

        # Check that we have all expected events
        song_ids = [SeparatedEvent.model_validate(message_payload(msg)).song_id for msg in messages]
        assert "song1" in song_ids
        assert "song2" in song_ids
        assert "song3" in song_ids
