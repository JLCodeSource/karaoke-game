import json
from typing import Any

import pytest

from separation_command_consumer import SeparationCommandConsumer
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.utils.redpanda import RedpandaClient


class TestSeparationCommandConsumer:
    """Test cases for SeparationCommandConsumer using real Redpanda clients."""

    @pytest.mark.asyncio
    async def test_init_with_client_and_topic(self) -> None:
        """Test consumer initialization with client and topic."""
        # Create a real client for testing
        client = RedpandaClient(client_id="test-consumer-init")
        topic = "test-topic-init"

        consumer = SeparationCommandConsumer(client=client, topic=topic)

        assert consumer.client == client
        assert consumer.topic == topic
        assert consumer.group_id == f"separation-command-consumer-{topic}"

    @pytest.mark.asyncio
    async def test_init_with_custom_group_id(self) -> None:
        """Test consumer initialization with custom group ID."""
        client = RedpandaClient(client_id="test-consumer-custom-group")
        topic = "test-topic-custom"
        custom_group_id = "my-custom-group"

        consumer = SeparationCommandConsumer(client=client, topic=topic, group_id=custom_group_id)

        assert consumer.client == client
        assert consumer.topic == topic
        assert consumer.group_id == custom_group_id

    @pytest.mark.asyncio
    async def test_init_default_group_id(self) -> None:
        """Test consumer initialization with default group ID generation."""
        client = RedpandaClient(client_id="test-consumer-default-group")
        topic = "test-topic-default"

        consumer = SeparationCommandConsumer(client=client, topic=topic)

        expected_group_id = f"separation-command-consumer-{topic}"
        assert consumer.group_id == expected_group_id

    @pytest.mark.asyncio
    async def test_parse_command_from_message_valid(self) -> None:
        """Test parsing a valid command from message."""
        client = RedpandaClient(client_id="test-consumer-parse")
        consumer = SeparationCommandConsumer(client=client, topic="test")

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
    async def test_parse_command_from_message_dict_content(self) -> None:
        """Test parsing command from message with dict content (not JSON string)."""
        client = RedpandaClient(client_id="test-consumer-dict")
        consumer = SeparationCommandConsumer(client=client, topic="test")

        command_data = {
            "song_id": "song123",
            "user_id": "user456",
            "command": "split",
            "request_id": "req789",
            "version": "1.0",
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
    async def test_parse_command_from_message_invalid_json(self) -> None:
        """Test parsing command from message with invalid JSON."""
        client = RedpandaClient(client_id="test-consumer-invalid-json")
        consumer = SeparationCommandConsumer(client=client, topic="test")

        message = {"value": {"content": "invalid json {"}}

        result = consumer._parse_command_from_message(message)  # noqa: SLF001

        assert result is None

    @pytest.mark.asyncio
    async def test_parse_command_from_message_missing_value(self) -> None:
        """Test parsing command from message with missing value."""
        client = RedpandaClient(client_id="test-consumer-missing-value")
        consumer = SeparationCommandConsumer(client=client, topic="test")

        message: dict[str, Any] = {}  # No value key

        result = consumer._parse_command_from_message(message)  # noqa: SLF001

        assert result is None

    @pytest.mark.asyncio
    async def test_parse_command_from_message_missing_content(self) -> None:
        """Test parsing command from message with missing content."""
        client = RedpandaClient(client_id="test-consumer-missing-content")
        consumer = SeparationCommandConsumer(client=client, topic="test")

        message: dict[str, Any] = {
            "value": {}  # No content key
        }

        result = consumer._parse_command_from_message(message)  # noqa: SLF001

        assert result is None

    @pytest.mark.asyncio
    async def test_parse_command_from_message_invalid_command_data(self) -> None:
        """Test parsing command from message with invalid command data."""
        client = RedpandaClient(client_id="test-consumer-invalid-data")
        consumer = SeparationCommandConsumer(client=client, topic="test")

        message = {"value": {"content": json.dumps({"invalid": "data"})}}

        result = consumer._parse_command_from_message(message)  # noqa: SLF001

        assert result is None
