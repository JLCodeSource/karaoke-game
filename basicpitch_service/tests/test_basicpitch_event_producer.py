"""
Unit tests for BasicPitchEventProducer.

Tests cover event production functionality with minimal mocking,
focusing on core logic while mocking external dependencies.
"""

from unittest.mock import AsyncMock

import pytest

from basicpitch_event_producer import BasicPitchEventProducer
from shared.schemas.melody_event import MelodyEvent, MelodyEventStatus
from shared.utils.redpanda import RedpandaClient


class TestBasicPitchEventProducer:
    """Test cases for BasicPitchEventProducer."""

    @pytest.fixture
    def event_topic(self) -> str:
        """Test event topic."""
        return "test-melody-events"

    @pytest.fixture
    def mock_client(self) -> AsyncMock:
        """Mock Redpanda client."""
        return AsyncMock(spec=RedpandaClient)

    @pytest.fixture
    def producer(self, mock_client: AsyncMock, event_topic: str) -> BasicPitchEventProducer:
        """Create test producer instance."""
        return BasicPitchEventProducer(client=mock_client, topic=event_topic)

    def test_init(self, mock_client: AsyncMock, event_topic: str) -> None:
        """Test producer initialization."""
        producer = BasicPitchEventProducer(client=mock_client, topic=event_topic)

        assert producer.client == mock_client
        assert producer.topic == event_topic

    def test_init_default_client(self, event_topic: str) -> None:
        """Test producer initialization with default client."""
        from unittest.mock import patch

        with patch("basicpitch_event_producer.RedpandaClient") as mock_client_class:
            mock_client = AsyncMock(spec=RedpandaClient)
            mock_client_class.return_value = mock_client

            producer = BasicPitchEventProducer(topic=event_topic)

            assert producer.client == mock_client
            assert producer.topic == event_topic
            mock_client_class.assert_called_once()

    def test_init_default_topic(self, mock_client: AsyncMock) -> None:
        """Test producer initialization with default topic."""
        producer = BasicPitchEventProducer(client=mock_client)

        assert producer.client == mock_client
        assert producer.topic is None

    @pytest.mark.asyncio
    async def test_connect(self, producer: BasicPitchEventProducer, mock_client: AsyncMock) -> None:
        """Test producer connection."""
        await producer.connect()

        mock_client.connect.assert_called_once()

    @pytest.mark.asyncio
    async def test_disconnect(self, producer: BasicPitchEventProducer, mock_client: AsyncMock) -> None:
        """Test producer disconnection."""
        await producer.disconnect()

        mock_client.disconnect.assert_called_once()

    @pytest.mark.asyncio
    async def test_send_with_topic_and_event(self, producer: BasicPitchEventProducer, mock_client: AsyncMock) -> None:
        """Test sending event with specified topic."""
        event = MelodyEvent(
            song_id="test-song",
            status=MelodyEventStatus.COMPLETE,
            request_id="test-request",
        )
        topic = "custom-topic"

        mock_client.send_message = AsyncMock()

        result = await producer.send(topic=topic, event=event)

        assert result is True
        mock_client.send_message.assert_called_once()
        call_args = mock_client.send_message.call_args
        assert call_args[0][0] == topic  # First argument is topic

    @pytest.mark.asyncio
    async def test_send_with_default_topic(
        self, producer: BasicPitchEventProducer, mock_client: AsyncMock, event_topic: str
    ) -> None:
        """Test sending event with default topic."""
        event = MelodyEvent(
            song_id="test-song",
            status=MelodyEventStatus.PROCESSING,
            request_id="test-request",
        )

        mock_client.send_message = AsyncMock()

        result = await producer.send(event=event)

        assert result is True
        mock_client.send_message.assert_called_once()
        call_args = mock_client.send_message.call_args
        assert call_args[0][0] == event_topic  # Should use default topic

    @pytest.mark.asyncio
    async def test_send_without_topic_or_default(self, mock_client: AsyncMock) -> None:
        """Test sending event without topic when no default is set."""
        producer = BasicPitchEventProducer(client=mock_client)  # No default topic
        event = MelodyEvent(
            song_id="test-song",
            status=MelodyEventStatus.ERROR,
            request_id="test-request",
        )

        result = await producer.send(event=event)

        assert result is False
        mock_client.send_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_send_without_event(self, producer: BasicPitchEventProducer, mock_client: AsyncMock) -> None:
        """Test sending without event."""
        result = await producer.send()

        assert result is False
        mock_client.send_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_send_with_send_failure(self, producer: BasicPitchEventProducer, mock_client: AsyncMock) -> None:
        """Test sending event with send failure."""
        event = MelodyEvent(
            song_id="test-song",
            status=MelodyEventStatus.ERROR,
            request_id="test-request",
        )

        mock_client.send_message = AsyncMock(side_effect=Exception("Send failed"))

        result = await producer.send(event=event)

        assert result is False
        mock_client.send_message.assert_called_once()

    @pytest.mark.asyncio
    async def test_send_event_serialization(self, producer: BasicPitchEventProducer, mock_client: AsyncMock) -> None:
        """Test that event is properly serialized to JSON."""
        import json

        event = MelodyEvent(
            song_id="test-song",
            status=MelodyEventStatus.COMPLETE,
            request_id="test-request",
            user_id="test-user",
            error="Test error",
            midi_minio_key="test-song.mid",
            json_minio_key="test-song.json",
        )

        mock_client.send_message = AsyncMock()

        result = await producer.send(event=event)

        assert result is True
        mock_client.send_message.assert_called_once()
        call_args = mock_client.send_message.call_args

        # Verify the message content is JSON-serialized event
        message_arg = call_args[0][1]  # Second argument is message
        parsed_message = json.loads(message_arg)

        assert parsed_message["song_id"] == "test-song"
        assert parsed_message["status"] == "complete"
        assert parsed_message["request_id"] == "test-request"
        assert parsed_message["user_id"] == "test-user"
        assert parsed_message["error"] == "Test error"
        assert parsed_message["midi_minio_key"] == "test-song.mid"
        assert parsed_message["json_minio_key"] == "test-song.json"

    @pytest.mark.asyncio
    async def test_create_topic(self, producer: BasicPitchEventProducer, mock_client: AsyncMock) -> None:
        """Test topic creation."""
        topic = "new-topic"

        mock_client.create_topic = AsyncMock(return_value=True)

        result = await producer.create_topic(topic)

        assert result is True
        mock_client.create_topic.assert_called_once_with(topic, 1, 1)

    @pytest.mark.asyncio
    async def test_create_topic_with_params(self, producer: BasicPitchEventProducer, mock_client: AsyncMock) -> None:
        """Test topic creation with custom parameters."""
        topic = "new-topic"
        partitions = 3
        replication_factor = 2

        mock_client.create_topic = AsyncMock(return_value=True)

        result = await producer.create_topic(topic, partitions, replication_factor)

        assert result is True
        mock_client.create_topic.assert_called_once_with(topic, partitions, replication_factor)

    @pytest.mark.asyncio
    async def test_delete_topic(self, producer: BasicPitchEventProducer, mock_client: AsyncMock) -> None:
        """Test topic deletion."""
        topic = "old-topic"

        mock_client.delete_topic = AsyncMock(return_value=True)

        result = await producer.delete_topic(topic)

        assert result is True
        mock_client.delete_topic.assert_called_once_with(topic)

    @pytest.mark.asyncio
    async def test_topic_exists(self, producer: BasicPitchEventProducer, mock_client: AsyncMock) -> None:
        """Test topic existence check."""
        topic = "existing-topic"

        mock_client.topic_exists = AsyncMock(return_value=True)

        result = await producer.topic_exists(topic)

        assert result is True
        mock_client.topic_exists.assert_called_once_with(topic)

    @pytest.mark.asyncio
    async def test_topic_exists_false(self, producer: BasicPitchEventProducer, mock_client: AsyncMock) -> None:
        """Test topic existence check when topic doesn't exist."""
        topic = "nonexistent-topic"

        mock_client.topic_exists = AsyncMock(return_value=False)

        result = await producer.topic_exists(topic)

        assert result is False
        mock_client.topic_exists.assert_called_once_with(topic)
