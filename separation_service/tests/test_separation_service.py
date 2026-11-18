"""
Comprehensive tests for Separation service components.
"""

import wave
from pathlib import Path

import pytest

from separation_command_consumer import SeparationCommandConsumer
from separation_event_producer import SeparationEventProducer
from separation_service import initialize_separation_service, separate_vocals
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


class TestSeparateVocalsFunction:
    """Comprehensive tests for the separate_vocals function."""

    @pytest.mark.asyncio
    async def test_separate_vocals_success(self, tmp_path: Path) -> None:
        """Test successful vocal separation."""
        # Create input file
        input_file = tmp_path / "input.wav"
        vocals_file = tmp_path / "vocals.wav"
        accomp_file = tmp_path / "accompaniment.wav"

        with wave.open(str(input_file), "w") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(44100)
            wf.writeframes(b"\x00" * 44100)

        # Execute separation
        await separate_vocals(str(input_file), str(vocals_file), str(accomp_file))

        # Verify output files exist and have content
        assert vocals_file.exists()
        assert accomp_file.exists()
        assert vocals_file.stat().st_size > 0
        assert accomp_file.stat().st_size > 0

    @pytest.mark.asyncio
    async def test_separate_vocals_input_file_not_found(self, tmp_path: Path) -> None:
        """Test handling of non-existent input file."""
        nonexistent_file = tmp_path / "nonexistent.wav"
        vocals_file = tmp_path / "vocals.wav"
        accomp_file = tmp_path / "accompaniment.wav"

        with pytest.raises(FileNotFoundError, match="Input audio file not found"):
            await separate_vocals(str(nonexistent_file), str(vocals_file), str(accomp_file))

    @pytest.mark.asyncio
    async def test_separate_vocals_output_file_exists(self, tmp_path: Path) -> None:
        """Test handling when output files already exist."""
        input_file = tmp_path / "input.wav"
        vocals_file = tmp_path / "vocals.wav"
        accomp_file = tmp_path / "accompaniment.wav"

        # Create input file
        with wave.open(str(input_file), "w") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(44100)
            wf.writeframes(b"\x00" * 44100)

        # Create existing output files
        vocals_file.write_bytes(b"existing content")
        accomp_file.write_bytes(b"existing content")

        with pytest.raises(FileExistsError, match="already exists"):
            await separate_vocals(str(input_file), str(vocals_file), str(accomp_file))

    @pytest.mark.asyncio
    async def test_separate_vocals_invalid_audio_format(self, tmp_path: Path) -> None:
        """Test handling of invalid audio format."""
        input_file = tmp_path / "invalid.wav"
        vocals_file = tmp_path / "vocals.wav"
        accomp_file = tmp_path / "accompaniment.wav"

        # Create file with invalid content
        input_file.write_text("This is not a WAV file")

        # Should raise SeparationError
        from separation_engine import SeparationError as SeparationError

        with pytest.raises(SeparationError, match="Failed to separate audio"):
            await separate_vocals(str(input_file), str(vocals_file), str(accomp_file))

    @pytest.mark.asyncio
    async def test_separate_vocals_empty_audio_file(self, tmp_path: Path) -> None:
        """Test handling of empty audio file."""
        input_file = tmp_path / "empty.wav"
        vocals_file = tmp_path / "vocals.wav"
        accomp_file = tmp_path / "accompaniment.wav"

        # Create empty WAV file
        with wave.open(str(input_file), "w") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(44100)
            wf.writeframes(b"")  # Empty frames

        # An empty file has nothing to separate: it is rejected with a clear error and no outputs are written
        from separation_engine import SeparationError

        with pytest.raises(SeparationError, match="no audio frames"):
            await separate_vocals(str(input_file), str(vocals_file), str(accomp_file))
        assert not vocals_file.exists()
        assert not accomp_file.exists()

    @pytest.mark.asyncio
    async def test_separate_vocals_custom_output_paths(self, tmp_path: Path) -> None:
        """Test separation with custom output paths."""
        input_file = tmp_path / "input.wav"
        custom_vocals = tmp_path / "custom" / "vocals.wav"
        custom_accomp = tmp_path / "custom" / "accompaniment.wav"

        # Create input file
        with wave.open(str(input_file), "w") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(44100)
            wf.writeframes(b"\x00" * 44100)

        # Create custom directory
        custom_vocals.parent.mkdir(parents=True, exist_ok=True)

        await separate_vocals(str(input_file), str(custom_vocals), str(custom_accomp))

        assert custom_vocals.exists()
        assert custom_accomp.exists()

    @pytest.mark.asyncio
    async def test_separate_vocals_separator_reuse(self) -> None:
        """Test that the separator instance is reused."""
        from separation_service import _get_separator

        # Get the separator instance
        separator1 = _get_separator()
        separator2 = _get_separator()

        # Verify it's the same instance (reused)
        assert separator1 is separator2

        # Verify it has the expected model
        assert hasattr(separator1, "separate")

    @pytest.mark.asyncio
    async def test_separate_vocals_with_mp3_input(self, tmp_path: Path) -> None:
        """Test separation with MP3 input file."""
        import subprocess

        # Create input WAV file
        wav_file = tmp_path / "input.wav"
        mp3_file = tmp_path / "input.mp3"
        vocals_file = tmp_path / "vocals.mp3"
        accomp_file = tmp_path / "accompaniment.mp3"

        # Create WAV file
        with wave.open(str(wav_file), "w") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(44100)
            wf.writeframes(b"\x00" * 44100)

        # Convert WAV to MP3 using ffmpeg
        subprocess.run(  # noqa: ASYNC221, S603
            [
                "/usr/bin/ffmpeg",
                "-y",
                "-i",
                str(wav_file),
                "-b:a",
                "192k",
                str(mp3_file),
            ],
            check=True,
            capture_output=True,
        )

        # Verify MP3 file was created
        assert mp3_file.exists()
        assert mp3_file.stat().st_size > 0

        # Test separation with MP3 input
        await separate_vocals(str(mp3_file), str(vocals_file), str(accomp_file))

        # Verify output files exist and have content
        assert vocals_file.exists()
        assert accomp_file.exists()
        assert vocals_file.stat().st_size > 0
        assert accomp_file.stat().st_size > 0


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
        original_env: dict[str, str] = {}
        env_vars: dict[str, str] = {
            "VOCAL_BUCKET": vocal_bucket,
            "ACCOMPANIMENT_BUCKET": accompaniment_bucket,
            "SEPARATED_EVENT_TOPIC": "test-separated-events",
            "AUDIO_COMMAND_TOPIC": "test-audio-commands",
            "MAX_CONCURRENT_SEPARATIONS": "3",
        }

        # Save original values and set new ones
        for key, value in env_vars.items():
            original_env[key] = os.environ.get(key) if os.environ.get(key) is not None else ""  # type: ignore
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
            for key, value in original_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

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


class TestServiceUtilityFunctions:
    """Tests for utility functions in separation_service."""

    def test_get_separator_singleton(self) -> None:
        """Test that _get_separator returns a singleton instance."""
        # Reset global separator
        import separation_service
        from separation_service import _get_separator

        separation_service._separator = None  # noqa: SLF001

        separator1 = _get_separator()
        separator2 = _get_separator()

        assert separator1 is separator2
        assert separator1 is not None

    def test_get_separator_model(self) -> None:
        """Test that the separator has the correct model."""
        from separation_service import _get_separator

        separator = _get_separator()

        # The separator should have the separate method
        assert hasattr(separator, "separate")

    @pytest.mark.asyncio
    async def test_convert_wav_to_mp3_success(self, tmp_path: Path) -> None:
        """Test successful WAV to MP3 conversion."""
        from separation_service import _convert_wav_to_mp3

        # Create a WAV file
        wav_file = tmp_path / "test.wav"
        mp3_file = tmp_path / "test.mp3"

        with wave.open(str(wav_file), "w") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(44100)
            wf.writeframes(b"\x00" * 44100)

        # Convert to MP3
        _convert_wav_to_mp3(str(wav_file), str(mp3_file))

        # Verify MP3 file was created
        assert mp3_file.exists()
        assert mp3_file.stat().st_size > 0

    @pytest.mark.asyncio
    async def test_convert_wav_to_mp3_input_not_found(self) -> None:
        """Test WAV to MP3 conversion with non-existent input file."""
        from separation_service import _convert_wav_to_mp3

        with pytest.raises(RuntimeError):
            _convert_wav_to_mp3("/nonexistent/input.wav", "/tmp/output.mp3")  # noqa: S108

    @pytest.mark.asyncio
    async def test_convert_wav_to_mp3_ffmpeg_error(self, tmp_path: Path) -> None:
        """Test WAV to MP3 conversion with ffmpeg error."""
        from separation_service import _convert_wav_to_mp3

        # Create a WAV file
        wav_file = tmp_path / "test.wav"
        _ = tmp_path / "test.mp3"

        with wave.open(str(wav_file), "w") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(44100)
            wf.writeframes(b"\x00" * 44100)

        # Try to convert to an invalid path (should cause ffmpeg error)
        with pytest.raises(RuntimeError, match="Failed to convert"):
            _convert_wav_to_mp3(str(wav_file), "/invalid/path/test.mp3")
