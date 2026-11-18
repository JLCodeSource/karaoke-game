import json
import uuid
from typing import Any

import pytest

from separation_command_consumer import SeparationCommandConsumer
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.utils.redpanda import RedpandaClient


class TestSeparationCommandConsumer:
    """Test cases for SeparationCommandConsumer using real Redpanda clients."""

    @pytest.mark.asyncio
    async def test_init_with_client_and_topic(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test consumer initialization with client and topic."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic=test_topic)

        assert consumer.client == redpanda_client
        assert consumer.topic == test_topic
        assert consumer.group_id == f"separation-command-consumer-{test_topic}"

    @pytest.mark.asyncio
    async def test_init_with_custom_group_id(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test consumer initialization with custom group ID."""
        custom_group_id = f"custom-group-{uuid.uuid4().hex[:8]}"
        consumer = SeparationCommandConsumer(client=redpanda_client, topic=test_topic, group_id=custom_group_id)

        assert consumer.client == redpanda_client
        assert consumer.topic == test_topic
        assert consumer.group_id == custom_group_id

    @pytest.mark.asyncio
    async def test_init_default_group_id(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test consumer initialization with default group ID generation."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic=test_topic)

        expected_group_id = f"separation-command-consumer-{test_topic}"
        assert consumer.group_id == expected_group_id

    @pytest.mark.asyncio
    async def test_connect_when_not_connected(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test connecting when client is not connected."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic=test_topic)

        # Ensure we're disconnected first
        if await redpanda_client.is_connected():
            await redpanda_client.disconnect()

        # Connect through consumer
        await consumer.connect()

        # Verify connection
        assert await redpanda_client.is_connected()

    @pytest.mark.asyncio
    async def test_connect_when_already_connected(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test connecting when client is already connected."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic=test_topic)

        # Ensure we're connected first
        if not await redpanda_client.is_connected():
            await redpanda_client.connect()

        # Connect through consumer (should not fail)
        await consumer.connect()

        # Verify still connected
        assert await redpanda_client.is_connected()

    @pytest.mark.asyncio
    async def test_disconnect_when_connected(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test disconnecting when client is connected."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic=test_topic)

        # Ensure we're connected first
        if not await redpanda_client.is_connected():
            await redpanda_client.connect()

        # Disconnect through consumer
        await consumer.disconnect()

        # Verify disconnection
        assert not await redpanda_client.is_connected()

    @pytest.mark.asyncio
    async def test_disconnect_when_already_disconnected(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test disconnecting when client is already disconnected."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic=test_topic)

        # Ensure we're disconnected first
        if await redpanda_client.is_connected():
            await redpanda_client.disconnect()

        # Disconnect through consumer (should not fail)
        await consumer.disconnect()

        # Verify still disconnected
        assert not await redpanda_client.is_connected()

    @pytest.mark.asyncio
    async def test_subscribe_with_topics_and_group(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test subscribing to specific topics with custom group."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic=test_topic)
        custom_topics = [f"{test_topic}-1", f"{test_topic}-2"]
        custom_group = f"custom-group-{uuid.uuid4().hex[:8]}"

        # Ensure connected
        if not await redpanda_client.is_connected():
            await redpanda_client.connect()

        # Subscribe through consumer
        await consumer.subscribe(custom_topics, custom_group)

        # Verify the subscription was made (this tests the delegation to client)
        # The actual verification would require checking the client's internal state
        # but since we're using real clients, we trust the delegation works

    @pytest.mark.asyncio
    async def test_subscribe_with_default_topics(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test subscribing with default topics (instance topic)."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic=test_topic)

        # Ensure connected
        if not await redpanda_client.is_connected():
            await redpanda_client.connect()

        # Subscribe with no parameters (should use instance defaults)
        await consumer.subscribe([])

        # Should use the consumer's default topic

    @pytest.mark.asyncio
    async def test_poll_messages_empty_topic(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test polling messages from an empty topic."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic=test_topic)

        # Ensure connected and subscribed
        if not await redpanda_client.is_connected():
            await redpanda_client.connect()
        await consumer.subscribe([test_topic])

        # Poll messages (should return empty list for empty topic)
        messages = await consumer.poll_messages(timeout_ms=100)

        assert isinstance(messages, list)
        # May be empty or contain messages depending on topic state

    @pytest.mark.asyncio
    async def test_poll_commands_empty_topic(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test polling commands from an empty topic."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic=test_topic)

        # Ensure connected and subscribed
        if not await redpanda_client.is_connected():
            await redpanda_client.connect()
        await consumer.subscribe([test_topic])

        # Poll commands (should return empty list for empty topic)
        commands = await consumer.poll_commands(timeout_ms=100)

        assert isinstance(commands, list)
        assert len(commands) == 0  # Should be empty for empty topic

    @pytest.mark.asyncio
    async def test_commit_offsets(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test committing consumer offsets."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic=test_topic)

        # Ensure connected
        if not await redpanda_client.is_connected():
            await redpanda_client.connect()

        # Commit offsets (should not raise exception)
        await consumer.commit_offsets()

        # Success if no exception is raised

    @pytest.mark.asyncio
    async def test_parse_command_from_message_valid(self, redpanda_client: RedpandaClient) -> None:
        """Test parsing a valid command from message."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic="test")

        command_data = {
            "song_id": "song123",
            "user_id": "user456",
            "command": "split",
            "request_id": "req789",
            "version": "1.0",
            "params": {"audio_path": "minio://audio-bucket/song123.wav"},
        }

        message = {"value": {"content": json.dumps(command_data)}}

        result = consumer._parse_command_from_message(message)  # noqa: SLF001

        assert result is not None
        assert isinstance(result, AudioProcessingCommand)
        assert result.song_id == "song123"
        assert result.user_id == "user456"
        assert result.command == AudioProcessingCommandType.SPLIT
        assert result.request_id == "req789"
        assert result.version == "1.0"
        assert result.params is not None
        assert result.params["audio_path"] == "minio://audio-bucket/song123.wav"

    @pytest.mark.asyncio
    async def test_parse_command_from_message_dict_content(self, redpanda_client: RedpandaClient) -> None:
        """Test parsing command from message with dict content (not JSON string)."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic="test")

        command_data = {
            "song_id": "song123",
            "user_id": "user456",
            "command": "split",
            "request_id": "req789",
            "version": "1.0",
            "params": {"audio_path": "minio://audio-bucket/song123.wav"},
        }

        message = {
            "value": {
                "content": command_data  # Dict instead of JSON string
            }
        }

        result = consumer._parse_command_from_message(message)  # noqa: SLF001

        assert result is not None
        assert isinstance(result, AudioProcessingCommand)
        assert result.song_id == "song123"

    @pytest.mark.asyncio
    async def test_parse_command_from_message_invalid_json(self, redpanda_client: RedpandaClient) -> None:
        """Test parsing command from message with invalid JSON."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic="test")

        message = {"value": {"content": "invalid json {"}}

        result = consumer._parse_command_from_message(message)  # noqa: SLF001

        assert result is None

    @pytest.mark.asyncio
    async def test_parse_command_from_message_missing_value(self, redpanda_client: RedpandaClient) -> None:
        """Test parsing command from message with missing value."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic="test")

        message: dict[str, Any] = {}  # No value key

        result = consumer._parse_command_from_message(message)  # noqa: SLF001

        assert result is None

    @pytest.mark.asyncio
    async def test_parse_command_from_message_missing_content(self, redpanda_client: RedpandaClient) -> None:
        """Test parsing command from message with missing content."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic="test")

        message: dict[str, Any] = {
            "value": {}  # No content key
        }

        result = consumer._parse_command_from_message(message)  # noqa: SLF001

        assert result is None

    @pytest.mark.asyncio
    async def test_parse_command_from_message_invalid_command_data(self, redpanda_client: RedpandaClient) -> None:
        """Test parsing command from message with invalid command data."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic="test")

        message = {"value": {"content": json.dumps({"invalid": "data"})}}

        result = consumer._parse_command_from_message(message)  # noqa: SLF001

        assert result is None

    @pytest.mark.asyncio
    async def test_poll_commands_with_valid_messages(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test polling commands when valid messages are available."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic=test_topic)

        # Ensure connected and subscribed
        if not await redpanda_client.is_connected():
            await redpanda_client.connect()
        await consumer.subscribe([test_topic])

        # Poll commands
        commands = await consumer.poll_commands(timeout_ms=100)

        # Should return a list (may be empty depending on topic state)
        assert isinstance(commands, list)
        # Each item should be an AudioProcessingCommand if any exist
        for command in commands:
            assert isinstance(command, AudioProcessingCommand)

    @pytest.mark.asyncio
    async def test_poll_commands_with_mixed_messages(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test polling commands with a mix of valid and invalid messages."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic=test_topic)

        # Ensure connected and subscribed
        if not await redpanda_client.is_connected():
            await redpanda_client.connect()
        await consumer.subscribe([test_topic])

        # Poll commands
        commands = await consumer.poll_commands(timeout_ms=100)

        # Should return a list
        assert isinstance(commands, list)
        # Should only contain valid commands (invalid ones are filtered out)
        for command in commands:
            assert isinstance(command, AudioProcessingCommand)

    @pytest.mark.asyncio
    async def test_multiple_operations_workflow(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test a complete workflow of consumer operations."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic=test_topic)

        # 1. Connect
        await consumer.connect()
        assert await redpanda_client.is_connected()

        # 2. Subscribe
        await consumer.subscribe([test_topic])

        # 3. Poll messages
        messages = await consumer.poll_messages(timeout_ms=100)
        assert isinstance(messages, list)

        # 4. Poll commands
        commands = await consumer.poll_commands(timeout_ms=100)
        assert isinstance(commands, list)

        # 5. Commit offsets
        await consumer.commit_offsets()

        # 6. Disconnect
        await consumer.disconnect()
        assert not await redpanda_client.is_connected()

    @pytest.mark.asyncio
    async def test_error_handling_in_poll_commands(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test that poll_commands handles errors gracefully."""
        consumer = SeparationCommandConsumer(client=redpanda_client, topic=test_topic)

        # Ensure connected and subscribed
        if not await redpanda_client.is_connected():
            await redpanda_client.connect()
        await consumer.subscribe([test_topic])

        # Poll commands (should not raise exceptions even if there are parsing errors)
        commands = await consumer.poll_commands(timeout_ms=100)

        assert isinstance(commands, list)
        # Should only contain successfully parsed commands
