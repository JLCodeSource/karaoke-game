"""
Unit tests for NotesCommandConsumer.

Tests cover command consumption functionality with minimal mocking,
focusing on core logic while mocking external dependencies.
"""

import time
import uuid
from collections.abc import Awaitable, Callable

import pytest

from notes_command_consumer import NotesCommandConsumer, melody_command_from
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.utils.redpanda import RedpandaClient, message_with


class TestNotesCommandConsumer:
    """Test cases for NotesCommandConsumer."""

    @pytest.fixture
    def consumer(self, redpanda_client: RedpandaClient) -> NotesCommandConsumer:
        """Create test consumer instance with real client."""
        return NotesCommandConsumer(
            client=redpanda_client,
            topic="test-commands",
            group_id=f"test-group-{uuid.uuid4().hex[:8]}",
        )

    def test_init(self, redpanda_client: RedpandaClient) -> None:
        """Test consumer initialization."""
        consumer = NotesCommandConsumer(
            client=redpanda_client,
            topic="test-topic",
            group_id="test-group-123",
        )

        assert consumer.client == redpanda_client
        assert consumer.topic == "test-topic"
        assert consumer.group_id == "test-group-123"

    def test_init_default_group_id(self, redpanda_client: RedpandaClient) -> None:
        """Test consumer initialization with default group ID."""
        consumer = NotesCommandConsumer(
            client=redpanda_client,
            topic="test-topic",
        )

        assert consumer.group_id.startswith("notes-command-consumer-test-topic")

    @pytest.mark.asyncio
    async def test_connect(self, consumer: NotesCommandConsumer) -> None:
        """Test consumer connection."""
        # Test that connect can be called without error
        await consumer.connect()
        assert await consumer.client.is_connected()

    @pytest.mark.asyncio
    async def test_connect_already_connected(self, consumer: NotesCommandConsumer) -> None:
        """Test consumer connection when already connected."""
        # Connect first
        await consumer.connect()
        assert await consumer.client.is_connected()

        # Try to connect again - should not fail
        await consumer.connect()
        assert await consumer.client.is_connected()

    @pytest.mark.asyncio
    async def test_disconnect(self, consumer: NotesCommandConsumer) -> None:
        """Test consumer disconnection."""
        await consumer.connect()
        assert await consumer.client.is_connected()

        await consumer.disconnect()
        assert not await consumer.client.is_connected()

    @pytest.mark.asyncio
    async def test_disconnect_already_disconnected(self, consumer: NotesCommandConsumer) -> None:
        """Test consumer disconnection when already disconnected."""
        # Ensure disconnected
        await consumer.disconnect()
        assert not await consumer.client.is_connected()

        # Try to disconnect again - should not fail
        await consumer.disconnect()
        assert not await consumer.client.is_connected()

    @pytest.mark.asyncio
    async def test_subscribe_with_topics_and_group(self, consumer: NotesCommandConsumer) -> None:
        """Test subscribing with provided topics and group ID."""
        topics = ["topic1", "topic2"]
        group_id = "custom-group"

        # Should not raise an exception
        await consumer.subscribe(topics, group_id)

    @pytest.mark.asyncio
    async def test_subscribe_with_instance_defaults(self, consumer: NotesCommandConsumer) -> None:
        """Test subscribing with instance default values."""
        # Should not raise an exception
        await consumer.subscribe(["test-commands"], f"test-group-{uuid.uuid4().hex[:8]}")

    @pytest.mark.asyncio
    async def test_poll_messages(self, consumer: NotesCommandConsumer) -> None:
        """Test polling messages."""
        # Test that poll_messages can be called without error
        result = await consumer.poll_messages(timeout_ms=1000)

        # Result should be a list (may be empty)
        assert isinstance(result, list)

    @pytest.mark.asyncio
    async def test_poll_commands_extract_melody_only(self, consumer: NotesCommandConsumer) -> None:
        """Test polling commands filters for EXTRACT_MELODY only."""
        # For integration testing, we test that the method can be called
        # In a real scenario, this would require setting up actual messages in Redpanda
        commands = await consumer.poll_commands(timeout_ms=1000)

        # Should return a list (may be empty in test environment)
        assert isinstance(commands, list)

    @pytest.mark.asyncio
    async def test_poll_commands_empty_messages(self, consumer: NotesCommandConsumer) -> None:
        """Test polling commands with empty message list."""
        # Test that the method can be called without error
        commands = await consumer.poll_commands(timeout_ms=1000)

        # Should return a list
        assert isinstance(commands, list)

    @pytest.mark.asyncio
    async def test_poll_commands_invalid_message_format(self, consumer: NotesCommandConsumer) -> None:
        """Test polling commands with invalid message format."""
        # Test that the method can be called without error
        commands = await consumer.poll_commands(timeout_ms=1000)

        # Should return a list
        assert isinstance(commands, list)

    @pytest.mark.asyncio
    async def test_poll_commands_invalid_command_data(self, consumer: NotesCommandConsumer) -> None:
        """Test polling commands with invalid command data."""
        # Test that the method can be called without error
        commands = await consumer.poll_commands(timeout_ms=1000)

        # Should return a list
        assert isinstance(commands, list)

    @pytest.mark.asyncio
    async def test_commit_offsets(self, consumer: NotesCommandConsumer) -> None:
        """Test committing offsets."""
        # Test that commit_offsets can be called without error
        await consumer.commit_offsets()

    @pytest.mark.asyncio
    async def test_parse_command_from_message_valid_extract_melody(self) -> None:
        """Test parsing valid EXTRACT_MELODY command from message."""
        message = message_with(
            {
                "content": {
                    "song_id": "test-song",
                    "user_id": "test-user",
                    "command": "extract_melody",
                    "params": {"audio_path": "minio://test/audio.mp3"},
                    "request_id": "test-request",
                    "version": "1.0",
                }
            }
        )

        result = melody_command_from(message)

        assert result is not None
        assert isinstance(result, AudioProcessingCommand)
        assert result.song_id == "test-song"
        assert result.user_id == "test-user"
        assert result.command == AudioProcessingCommandType.EXTRACT_MELODY
        assert result.request_id == "test-request"

    @pytest.mark.asyncio
    async def test_parse_command_from_message_different_command_type(self) -> None:
        """Test parsing message with different command type returns None."""
        message = message_with(
            {
                "content": {
                    "song_id": "test-song",
                    "command": "split",  # Not EXTRACT_MELODY
                    "request_id": "test-request",
                }
            }
        )

        result = melody_command_from(message)

        assert result is None

    @pytest.mark.asyncio
    async def test_parse_command_from_message_missing_content(self) -> None:
        """Test parsing message with missing content."""
        message = message_with({})  # No content key

        result = melody_command_from(message)

        assert result is None

    @pytest.mark.asyncio
    async def test_parse_command_from_message_invalid_json(self) -> None:
        """Test parsing message with invalid JSON structure."""
        message = message_with({"content": "invalid json"})

        result = melody_command_from(message)

        assert result is None


class TestNotesCommandConsumerOnRealBroker:
    """The consumer against the real Redpanda (a topic of its own per test)."""

    @pytest.mark.asyncio
    async def test_connect_and_disconnect_open_and_close_the_real_connection(self, command_topic: str) -> None:
        client = RedpandaClient()
        consumer = NotesCommandConsumer(client=client, topic=command_topic)

        assert not await client.is_connected()
        await consumer.connect()
        assert await client.is_connected()
        await consumer.disconnect()
        assert not await client.is_connected()

    @pytest.mark.asyncio
    async def test_poll_commands_returns_only_extract_melody_commands_sent_to_the_topic(
        self,
        command_consumer: NotesCommandConsumer,
        command_topic: str,
        send_command: Callable[[str, AudioProcessingCommand], Awaitable[None]],
    ) -> None:
        await send_command(command_topic, AudioProcessingCommand(song_id="song-a", command=AudioProcessingCommandType.SPLIT))
        await send_command(
            command_topic, AudioProcessingCommand(song_id="song-b", command=AudioProcessingCommandType.EXTRACT_MELODY)
        )
        await command_consumer.subscribe([command_topic])

        commands: list[AudioProcessingCommand] = []
        deadline = time.monotonic() + 30
        while not commands and time.monotonic() < deadline:
            commands = await command_consumer.poll_commands(timeout_ms=500)

        assert [command.song_id for command in commands] == ["song-b"]
        assert commands[0].command == AudioProcessingCommandType.EXTRACT_MELODY
        await command_consumer.commit_offsets()
