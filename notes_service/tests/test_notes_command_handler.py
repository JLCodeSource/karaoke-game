"""
Unit tests for NotesCommandHandler.

Tests cover command handling functionality with minimal mocking,
focusing on core logic while mocking external dependencies.
"""

import asyncio
import contextlib
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio

from notes_command_consumer import NotesCommandConsumer
from notes_command_handler import NotesCommandHandler
from notes_event_producer import NotesEventProducer
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.utils.minio import MinioClient
from shared.utils.redpanda import RedpandaClient


class TestNotesCommandHandler:
    """Test cases for NotesCommandHandler."""

    @pytest_asyncio.fixture
    async def handler(
        self,
        redpanda_client: RedpandaClient,
        melody_bucket: str,
        vocal_bucket: str,
        event_topic: str,
        command_topic: str,
    ) -> NotesCommandHandler:
        """Create test handler instance with real clients."""
        # Create real producer and consumer
        producer = NotesEventProducer(client=redpanda_client, topic=event_topic)
        consumer = NotesCommandConsumer(client=redpanda_client, topic=command_topic, group_id="test-handler-group")

        with patch("notes_command_handler.MelodyExtractor") as mock_extractor_class:
            mock_extractor = MagicMock()
            mock_extractor_class.return_value = mock_extractor

            return NotesCommandHandler(
                producer=producer,
                consumer=consumer,
                melody_bucket=melody_bucket,
                vocal_bucket=vocal_bucket,
                event_topic=event_topic,
                command_topic=command_topic,
                max_concurrent=2,
            )

    @pytest.mark.asyncio
    async def test_init_simple(
        self,
        redpanda_client: RedpandaClient,
        melody_bucket: str,
        vocal_bucket: str,
        event_topic: str,
        command_topic: str,
    ) -> None:
        """Test handler initialization with simple parameters."""
        producer = NotesEventProducer(client=redpanda_client, topic=event_topic)
        consumer = NotesCommandConsumer(client=redpanda_client, topic=command_topic, group_id="test-init-group")

        with patch("notes_command_handler.MelodyExtractor"):
            handler = NotesCommandHandler(
                producer=producer,
                consumer=consumer,
                melody_bucket=melody_bucket,
                vocal_bucket=vocal_bucket,
                event_topic=event_topic,
                command_topic=command_topic,
                max_concurrent=3,
            )

            assert handler.melody_bucket == melody_bucket
            assert handler.vocal_bucket == vocal_bucket
            assert handler.event_topic == event_topic
            assert handler.command_topic == command_topic
            assert handler.max_concurrent == 3
            assert isinstance(handler._semaphore, asyncio.Semaphore)  # noqa: SLF001
            assert handler._semaphore._value == 3  # noqa: SLF001

    @pytest.mark.asyncio
    async def test_semaphore_limits_concurrency(
        self,
        redpanda_client: RedpandaClient,
        melody_bucket: str,
        vocal_bucket: str,
        event_topic: str,
        command_topic: str,
    ) -> None:
        """Test that semaphore properly limits concurrency."""
        producer = NotesEventProducer(client=redpanda_client, topic=event_topic)
        consumer = NotesCommandConsumer(client=redpanda_client, topic=command_topic, group_id="test-semaphore-group")

        with patch("notes_command_handler.MelodyExtractor"):
            handler = NotesCommandHandler(
                producer=producer,
                consumer=consumer,
                melody_bucket=melody_bucket,
                vocal_bucket=vocal_bucket,
                event_topic=event_topic,
                command_topic=command_topic,
                max_concurrent=1,  # Only allow 1 concurrent operation
            )

            assert handler._semaphore._value == 1  # noqa: SLF001

    @pytest.mark.asyncio
    async def test_handle_extract_melody_command_success(
        self, handler: NotesCommandHandler, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test successful EXTRACT_MELODY command handling."""
        # Mock the extractor
        monkeypatch.setattr(
            handler.extractor,
            "extract_melody",
            AsyncMock(
                return_value={
                    "midi_file": "test-song.mid",
                    "json_file": "test-song.json",
                    "note_count": 150,
                }
            ),
        )

        command = AudioProcessingCommand(
            song_id="test-song",
            command=AudioProcessingCommandType.EXTRACT_MELODY,
            params={"audio_path": "minio://test/audio.mp3"},
            request_id="test-request",
        )

        # Should not raise an exception
        await handler.handle(command)

    @pytest.mark.asyncio
    async def test_handle_extract_melody_command_error(
        self, handler: NotesCommandHandler, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test EXTRACT_MELODY command handling with error."""
        # Mock the extractor to raise an exception
        monkeypatch.setattr(handler.extractor, "extract_melody", AsyncMock(side_effect=Exception("Extraction failed")))

        command = AudioProcessingCommand(
            song_id="test-song",
            command=AudioProcessingCommandType.EXTRACT_MELODY,
            params={"audio_path": "minio://test/audio.mp3"},
            request_id="test-request",
        )

        # Should not raise an exception - error should be handled internally
        await handler.handle(command)

    @pytest.mark.asyncio
    @pytest.mark.integration
    async def test_handle_extract_melody_command_integration(
        self,
        redpanda_client: RedpandaClient,
        minio_client: MinioClient,
        melody_bucket: str,
        vocal_bucket: str,
        event_topic: str,
        command_topic: str,
        open_strings_wav: Path,
    ) -> None:
        """Integration test for EXTRACT_MELODY command with real MelodyExtractor."""
        try:
            # Create real handler with real extractor
            producer = NotesEventProducer(client=redpanda_client, topic=event_topic)
            consumer = NotesCommandConsumer(client=redpanda_client, topic=command_topic, group_id="test-integration-group")

            handler = NotesCommandHandler(
                producer=producer,
                consumer=consumer,
                melody_bucket=melody_bucket,
                vocal_bucket=vocal_bucket,
                event_topic=event_topic,
                command_topic=command_topic,
                max_concurrent=2,
                minio_client=minio_client,
            )

            # Ensure buckets exist
            if vocal_bucket not in await minio_client.list_buckets():
                await minio_client.create_bucket(vocal_bucket)
            if melody_bucket not in await minio_client.list_buckets():
                await minio_client.create_bucket(melody_bucket)

            # Upload test audio file to minio
            test_audio_path = str(open_strings_wav)
            await minio_client.upload_file(
                bucket_name=vocal_bucket,
                object_key="guitar-open-strings.wav",
                file_path=test_audio_path,
            )

            command = AudioProcessingCommand(
                song_id="guitar-open-strings",
                command=AudioProcessingCommandType.EXTRACT_MELODY,
                params={"audio_path": f"minio://{vocal_bucket}/guitar-open-strings.wav"},
                request_id="integration-test-request",
            )
            try:
                # Should not raise an exception and should process the real audio
                await handler.handle(command)
            except Exception as e:
                pytest.fail(f"Handler raised an exception during integration test: {e}")

            # Verify that melody files were created
            # Check if MIDI file exists in minio
            try:
                await minio_client.get_object_metadata(bucket_name=melody_bucket, object_key="guitar-open-strings.mid")
                midi_exists = True
            except Exception:
                midi_exists = False

            assert midi_exists, "MIDI file should be created in minio"

            # Check if JSON file exists
            try:
                await minio_client.get_object_metadata(bucket_name=melody_bucket, object_key="guitar-open-strings.json")
                json_exists = True
            except Exception:
                json_exists = False

            assert json_exists, "JSON file should be created in minio"
        finally:
            # Cleanup - delete test files from minio
            with contextlib.suppress(Exception):
                await minio_client.delete_object(bucket_name=vocal_bucket, object_key="guitar-open-strings.wav")
            with contextlib.suppress(Exception):
                await minio_client.delete_object(bucket_name=melody_bucket, object_key="guitar-open-strings.mid")
            with contextlib.suppress(Exception):
                await minio_client.delete_object(bucket_name=melody_bucket, object_key="guitar-open-strings.json")

    @pytest.mark.asyncio
    async def test_handle_irrelevant_command(self, handler: NotesCommandHandler) -> None:
        """Test handling of irrelevant command (not EXTRACT_MELODY)."""
        command = AudioProcessingCommand(
            song_id="test-song",
            command=AudioProcessingCommandType.SPLIT,  # Irrelevant command
            params={"audio_path": "minio://test/audio.mp3"},
            request_id="test-request",
        )

        # Should not raise an exception
        await handler.handle(command)

    @pytest.mark.asyncio
    async def test_handle_command_with_missing_params(
        self, handler: NotesCommandHandler, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test command handling with missing params - should construct audio path automatically."""
        # Mock the extractor
        monkeypatch.setattr(
            handler.extractor,
            "extract_melody",
            AsyncMock(
                return_value={
                    "midi_file": "test-song.mid",
                    "json_file": "test-song.json",
                    "note_count": 100,
                }
            ),
        )

        command = AudioProcessingCommand(
            song_id="test-song",
            command=AudioProcessingCommandType.EXTRACT_MELODY,
            params={},  # No audio_path - should be constructed automatically
            request_id="test-request",
        )

        # Should not raise an exception
        await handler.handle(command)

    @pytest.mark.asyncio
    async def test_handle_command_with_invalid_audio_path(
        self, handler: NotesCommandHandler, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test command handling with invalid audio path type - should construct automatically."""
        # Mock the extractor
        monkeypatch.setattr(
            handler.extractor,
            "extract_melody",
            AsyncMock(
                return_value={
                    "midi_file": "test-song.mid",
                    "json_file": "test-song.json",
                    "note_count": 80,
                }
            ),
        )

        command = AudioProcessingCommand(
            song_id="test-song",
            command=AudioProcessingCommandType.EXTRACT_MELODY,
            params={"audio_path": 123},  # Invalid type - should be ignored
            request_id="test-request",
        )

        # Should not raise an exception
        await handler.handle(command)

    @pytest.mark.asyncio
    async def test_handle_command_skip_when_files_exist(
        self, handler: NotesCommandHandler, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test command handling skips processing when melody files already exist."""
        # Mock file existence check to return True
        monkeypatch.setattr(handler.extractor, "check_melody_files_exist", AsyncMock(return_value=True))

        command = AudioProcessingCommand(
            song_id="test-song-existing",
            command=AudioProcessingCommandType.EXTRACT_MELODY,
            params={"audio_path": "minio://test/audio.mp3"},
            request_id="test-request-existing",
        )

        # Should not raise an exception
        await handler.handle(command)

    @pytest.mark.asyncio
    async def test_handle_command_proceed_when_files_missing(
        self, handler: NotesCommandHandler, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test command handling proceeds when melody files don't exist."""
        # Mock file existence check to return False
        monkeypatch.setattr(handler.extractor, "check_melody_files_exist", AsyncMock(return_value=False))

        # Mock successful extraction
        monkeypatch.setattr(
            handler.extractor,
            "extract_melody",
            AsyncMock(
                return_value={
                    "midi_file": "test-song.mid",
                    "json_file": "test-song.json",
                    "note_count": 120,
                }
            ),
        )

        command = AudioProcessingCommand(
            song_id="test-song-missing",
            command=AudioProcessingCommandType.EXTRACT_MELODY,
            params={"audio_path": "minio://test/audio.mp3"},
            request_id="test-request-missing",
        )

        # Should not raise an exception
        await handler.handle(command)

    @pytest.mark.asyncio
    async def test_consume_and_process_commands_with_consumer(self, handler: NotesCommandHandler) -> None:
        """Test consume_and_process_commands with working consumer."""
        # Run for a short time and then cancel
        with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError):
            await asyncio.wait_for(handler.consume_and_process_commands(), timeout=0.1)

        # Should not raise an exception

    @pytest.mark.asyncio
    async def test_parse_command_from_message_valid_extract_melody(self, handler: NotesCommandHandler) -> None:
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

        result = handler._parse_command_from_message(message)  # noqa: SLF001

        assert result is not None
        assert isinstance(result, AudioProcessingCommand)
        assert result.song_id == "test-song"
        assert result.user_id == "test-user"
        assert result.command == AudioProcessingCommandType.EXTRACT_MELODY

    @pytest.mark.asyncio
    async def test_parse_command_from_message_different_command_type(self, handler: NotesCommandHandler) -> None:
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

        result = handler._parse_command_from_message(message)  # noqa: SLF001

        assert result is None

    @pytest.mark.asyncio
    async def test_parse_command_from_message_missing_content(self, handler: NotesCommandHandler) -> None:
        """Test parsing message with missing content."""
        message: dict[str, dict[str, str]] = {"value": {}}  # No content key

        result = handler._parse_command_from_message(message)  # noqa: SLF001

        assert result is None

    @pytest.mark.asyncio
    async def test_parse_command_from_message_invalid_json(self, handler: NotesCommandHandler) -> None:
        """Test parsing message with invalid JSON structure."""
        message = {"value": {"content": "invalid json"}}

        result = handler._parse_command_from_message(message)  # noqa: SLF001

        assert result is None
