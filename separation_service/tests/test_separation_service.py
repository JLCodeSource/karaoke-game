"""
Comprehensive tests for Separation service components.
"""

import pytest

from separation_command_consumer import SeparationCommandConsumer
from separation_event_producer import SeparationEventProducer
from separation_service import initialize_separation_service
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.utils.redpanda import RedpandaClient


class TestSeparationServiceBasic:
    """Basic tests for Separation service components."""

    @pytest.mark.asyncio
    async def test_command_consumer_creation(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test that command consumer can be created."""
        consumer = SeparationCommandConsumer(redpanda_client, test_topic)
        assert consumer.client == redpanda_client
        assert consumer.topic == test_topic

    @pytest.mark.asyncio
    async def test_event_producer_creation(self, redpanda_client: RedpandaClient, test_topic: str) -> None:
        """Test that event producer can be created."""
        producer = SeparationEventProducer(redpanda_client, test_topic)
        assert producer.client == redpanda_client
        assert producer.topic == test_topic

    def test_audio_command_creation(self) -> None:
        """Test that AudioProcessingCommand can be created."""
        command = AudioProcessingCommand(
            song_id="test-song", command=AudioProcessingCommandType.SPLIT, params={"audio_path": "minio://test/audio.mp3"}
        )
        assert command.song_id == "test-song"
        assert command.command == AudioProcessingCommandType.SPLIT
        assert command.params is not None
        assert command.params["audio_path"] == "minio://test/audio.mp3"


class TestStartSeparationService:
    """Tests for the start_separation_service function."""

    @pytest.mark.asyncio
    async def test_start_separation_service_success(self) -> None:
        """Test successful service startup."""
        # Execute
        handler = await initialize_separation_service()

        # Verify that the service components were created
        assert handler is not None
        assert hasattr(handler, "producer")
        assert hasattr(handler, "consumer")
        assert hasattr(handler, "separator")
        assert hasattr(handler.separator, "vocal_bucket")
        assert hasattr(handler.separator, "accompaniment_bucket")

    @pytest.mark.asyncio
    async def test_start_separation_service_with_env_vars(self, vocal_bucket: str, accompaniment_bucket: str) -> None:
        """Test service startup with environment variables using fixture-provided buckets and topics."""
        import os

        # Set custom environment variables using fixtures
        original_env: dict[str, str | None] = {}
        env_vars: dict[str, str] = {
            "VOCAL_BUCKET": vocal_bucket,
            "ACCOMPANIMENT_BUCKET": accompaniment_bucket,
            "SEPARATED_EVENT_TOPIC": "test-separated-events",
            "AUDIO_COMMAND_TOPIC": "test-audio-commands",
            "MAX_CONCURRENT_SEPARATIONS": "3",
        }

        # Save original values and set new ones
        for key, value in env_vars.items():
            original_env[key] = os.environ.get(key)
            os.environ[key] = value

        try:
            # Initialize service with custom env vars
            handler = await initialize_separation_service()

            # Verify the handler was created with custom values
            assert handler is not None
            assert hasattr(handler, "separator")
            assert handler.separator.vocal_bucket == vocal_bucket
            assert handler.separator.accompaniment_bucket == accompaniment_bucket
            assert handler.event_topic == "test-separated-events"
            assert handler.command_topic == "test-audio-commands"
            assert handler.max_concurrent == 3

        finally:
            # Restore original environment variables
            for key, original in original_env.items():
                if original is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = original

    @pytest.mark.asyncio
    async def test_start_separation_service_default_values(self) -> None:
        """Test service startup with default values."""
        import os

        # Clear any existing environment variables that might affect defaults
        env_vars_to_clear = [
            "VOCAL_BUCKET",
            "ACCOMPANIMENT_BUCKET",
            "SEPARATED_EVENT_TOPIC",
            "AUDIO_COMMAND_TOPIC",
            "MAX_CONCURRENT_SEPARATIONS",
        ]

        original_env = {}
        for key in env_vars_to_clear:
            original_env[key] = os.environ.get(key)
            os.environ.pop(key, None)

        try:
            # Initialize service with default values
            handler = await initialize_separation_service()

            # Verify the handler was created with default values
            assert handler is not None
            assert hasattr(handler, "separator")
            assert handler.separator.vocal_bucket == "karaoke-vocals"
            assert handler.separator.accompaniment_bucket == "karaoke-accompaniment"
            assert handler.event_topic == "separated-events"
            assert handler.command_topic == "audio-commands"
            assert handler.max_concurrent == 5

        finally:
            # Restore original environment variables
            for key, value in original_env.items():
                if value is not None:
                    os.environ[key] = value


class TestServiceIntegration:
    """Integration tests for the complete service workflow."""

    @pytest.mark.asyncio
    async def test_full_service_workflow_simulation(
        self, event_producer: SeparationEventProducer, command_consumer: SeparationCommandConsumer
    ) -> None:
        """Test a simulated full service workflow."""
        # Test that all components can be instantiated together

        # Verify they have the expected interfaces
        assert hasattr(event_producer, "send")
        assert hasattr(event_producer, "connect")
        assert hasattr(event_producer, "disconnect")

        assert hasattr(command_consumer, "poll_messages")
        assert hasattr(command_consumer, "poll_commands")
        assert hasattr(command_consumer, "connect")
        assert hasattr(command_consumer, "disconnect")

        # Test basic connectivity
        await event_producer.connect()
        await command_consumer.connect()

        await event_producer.disconnect()
        await command_consumer.disconnect()
