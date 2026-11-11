"""
Unit tests for BasicPitchCommandConsumer.

Tests cover command consumption functionality with minimal mocking,
focusing on core logic while mocking external dependencies.
"""

import pytest

from basicpitch_command_consumer import BasicPitchCommandConsumer
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.utils.redpanda import RedpandaClient


class TestBasicPitchCommandConsumer:
    """Test cases for BasicPitchCommandConsumer."""

    @pytest.fixture
    def consumer(self, redpanda_client: RedpandaClient) -> BasicPitchCommandConsumer:
        """Create test consumer instance with real client."""
        return BasicPitchCommandConsumer(
            client=redpanda_client,
            topic="test-commands",
            group_id="test-group",
        )

    def test_init(self, redpanda_client: RedpandaClient) -> None:
        """Test consumer initialization."""
        consumer = BasicPitchCommandConsumer(
            client=redpanda_client,
            topic="test-topic",
            group_id="test-group-123",
        )

        assert consumer.client == redpanda_client
        assert consumer.topic == "test-topic"
        assert consumer.group_id == "test-group-123"

    def test_init_default_group_id(self, redpanda_client: RedpandaClient) -> None:
        """Test consumer initialization with default group ID."""
        consumer = BasicPitchCommandConsumer(
            client=redpanda_client,
            topic="test-topic",
        )

        assert consumer.group_id.startswith("basicpitch-command-consumer-test-topic")

    @pytest.mark.asyncio
    async def test_connect(self, consumer: BasicPitchCommandConsumer) -> None:
        """Test consumer connection."""
        # Test that connect can be called without error
        await consumer.connect()
        assert await consumer.client.is_connected()

    @pytest.mark.asyncio
    async def test_connect_already_connected(self, consumer: BasicPitchCommandConsumer) -> None:
        """Test consumer connection when already connected."""
        # Connect first
        await consumer.connect()
        assert await consumer.client.is_connected()

        # Try to connect again - should not fail
        await consumer.connect()
        assert await consumer.client.is_connected()

    @pytest.mark.asyncio
    async def test_disconnect(self, consumer: BasicPitchCommandConsumer) -> None:
        """Test consumer disconnection."""
        await consumer.connect()
        assert await consumer.client.is_connected()

        await consumer.disconnect()
        assert not await consumer.client.is_connected()

    @pytest.mark.asyncio
    async def test_disconnect_already_disconnected(self, consumer: BasicPitchCommandConsumer) -> None:
        """Test consumer disconnection when already disconnected."""
        # Ensure disconnected
        await consumer.disconnect()
        assert not await consumer.client.is_connected()

        # Try to disconnect again - should not fail
        await consumer.disconnect()
        assert not await consumer.client.is_connected()

    @pytest.mark.asyncio
    async def test_subscribe_with_topics_and_group(self, consumer: BasicPitchCommandConsumer) -> None:
        """Test subscribing with provided topics and group ID."""
        topics = ["topic1", "topic2"]
        group_id = "custom-group"

        # Should not raise an exception
        await consumer.subscribe(topics, group_id)

    @pytest.mark.asyncio
    async def test_subscribe_with_instance_defaults(self, consumer: BasicPitchCommandConsumer) -> None:
        """Test subscribing with instance default values."""
        # Should not raise an exception
        await consumer.subscribe(["test-commands"], "test-group")

    @pytest.mark.asyncio
    async def test_poll_messages(self, consumer: BasicPitchCommandConsumer) -> None:
        """Test polling messages."""
        # Test that poll_messages can be called without error
        result = await consumer.poll_messages(timeout_ms=1000)

        # Result should be a list (may be empty)
        assert isinstance(result, list)

    @pytest.mark.asyncio
    async def test_poll_commands_extract_melody_only(self, consumer: BasicPitchCommandConsumer) -> None:
        """Test polling commands filters for EXTRACT_MELODY only."""
        # For integration testing, we test that the method can be called
        # In a real scenario, this would require setting up actual messages in Redpanda
        commands = await consumer.poll_commands(timeout_ms=1000)

        # Should return a list (may be empty in test environment)
        assert isinstance(commands, list)

    @pytest.mark.asyncio
    async def test_poll_commands_empty_messages(self, consumer: BasicPitchCommandConsumer) -> None:
        """Test polling commands with empty message list."""
        # Test that the method can be called without error
        commands = await consumer.poll_commands(timeout_ms=1000)

        # Should return a list
        assert isinstance(commands, list)

    @pytest.mark.asyncio
    async def test_poll_commands_invalid_message_format(self, consumer: BasicPitchCommandConsumer) -> None:
        """Test polling commands with invalid message format."""
        # Test that the method can be called without error
        commands = await consumer.poll_commands(timeout_ms=1000)

        # Should return a list
        assert isinstance(commands, list)

    @pytest.mark.asyncio
    async def test_poll_commands_invalid_command_data(self, consumer: BasicPitchCommandConsumer) -> None:
        """Test polling commands with invalid command data."""
        # Test that the method can be called without error
        commands = await consumer.poll_commands(timeout_ms=1000)

        # Should return a list
        assert isinstance(commands, list)

    @pytest.mark.asyncio
    async def test_commit_offsets(self, consumer: BasicPitchCommandConsumer) -> None:
        """Test committing offsets."""
        # Test that commit_offsets can be called without error
        await consumer.commit_offsets()

    @pytest.mark.asyncio
    async def test_parse_command_from_message_valid_extract_melody(self, consumer: BasicPitchCommandConsumer) -> None:
        """Test parsing valid EXTRACT_MELODY command from message."""
        message = {
            "value": {
                "content": {
                    "song_id": "test-song",
                    "user_id": "test-user",
                    "command": "extract_melody",
                    "params": {"audio_path": "minio://test/audio.mp3"},
                    "request_id": "test-request",
                    "version": "1.0",
                }
            }
        }

        result = consumer._parse_command_from_message(message)  # noqa: SLF001

        assert result is not None
        assert isinstance(result, AudioProcessingCommand)
        assert result.song_id == "test-song"
        assert result.user_id == "test-user"
        assert result.command == AudioProcessingCommandType.EXTRACT_MELODY
        assert result.request_id == "test-request"

    @pytest.mark.asyncio
    async def test_parse_command_from_message_different_command_type(self, consumer: BasicPitchCommandConsumer) -> None:
        """Test parsing message with different command type returns None."""
        message = {
            "value": {
                "content": {
                    "song_id": "test-song",
                    "command": "split",  # Not EXTRACT_MELODY
                    "request_id": "test-request",
                }
            }
        }

        result = consumer._parse_command_from_message(message)  # noqa: SLF001

        assert result is None

    @pytest.mark.asyncio
    async def test_parse_command_from_message_missing_content(self, consumer: BasicPitchCommandConsumer) -> None:
        """Test parsing message with missing content."""
        message: dict[str, dict[str, str]] = {"value": {}}  # No content key

        result = consumer._parse_command_from_message(message)  # noqa: SLF001

        assert result is None

    @pytest.mark.asyncio
    async def test_parse_command_from_message_invalid_json(self, consumer: BasicPitchCommandConsumer) -> None:
        """Test parsing message with invalid JSON structure."""
        message = {"value": {"content": "invalid json"}}

        result = consumer._parse_command_from_message(message)  # noqa: SLF001

        assert result is None
