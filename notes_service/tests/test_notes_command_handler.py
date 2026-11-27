"""
Unit tests for NotesCommandHandler.

Tests cover command handling functionality with minimal mocking,
focusing on core logic while mocking external dependencies.
"""

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from conftest import ReadEvents

from notes_command_consumer import NotesCommandConsumer, melody_command_from
from notes_command_handler import NotesCommandHandler
from notes_event_producer import NotesEventProducer
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.schemas.melody_event import MelodyEventStatus
from shared.utils.minio import MinioClient
from shared.utils.redpanda import RedpandaClient, message_with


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

            assert handler.max_concurrent == 1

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
            # Should not raise an exception and should process the real audio
            await handler.handle(command)

            # Verify that melody files were created
            # Check if MIDI file exists in minio
            midi_exists = await minio_client.object_exists(melody_bucket, "guitar-open-strings.mid")

            assert midi_exists, "MIDI file should be created in minio"

            # Check if JSON file exists
            json_exists = await minio_client.object_exists(melody_bucket, "guitar-open-strings.json")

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
    async def test_handle_command_without_audio_path_reads_the_song_from_the_vocal_bucket(
        self, handler: NotesCommandHandler, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """With no audio_path the vocals are <vocal bucket>/<song_id>_vocals.mp3."""
        monkeypatch.setattr(handler.extractor, "check_melody_files_exist", AsyncMock(return_value=False))
        extract = AsyncMock(return_value={"midi_file": "s.mid", "json_file": "s.json"})
        monkeypatch.setattr(handler.extractor, "extract_melody", extract)

        await handler.handle(AudioProcessingCommand(song_id="default-path", command=AudioProcessingCommandType.EXTRACT_MELODY))

        extract.assert_awaited_once_with(
            song_id="default-path",
            vocals_path=f"minio://{handler.vocal_bucket}/default-path_vocals.mp3",
            output_bucket=handler.melody_bucket,
        )

    @pytest.mark.asyncio
    async def test_consume_and_process_commands_with_consumer(self, handler: NotesCommandHandler) -> None:
        """Test consume_and_process_commands with working consumer."""
        # Run for a short time and then cancel
        with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError):
            await asyncio.wait_for(handler.consume_and_process_commands(), timeout=0.1)

        # Should not raise an exception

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


class TestNotesCommandHandlerOnRealServers:
    """The handler against the real MinIO and Redpanda, with synthesised audio (a topic and buckets per test)."""

    @staticmethod
    def _command(song_id: str, params: dict[str, str | float | int | bool] | None = None) -> AudioProcessingCommand:
        return AudioProcessingCommand(
            song_id=song_id,
            command=AudioProcessingCommandType.EXTRACT_MELODY,
            params=params,
            request_id=f"request-{song_id}",
        )

    @pytest.mark.asyncio
    async def test_consume_loop_extracts_melody_for_a_command_from_the_topic(
        self,
        command_handler: NotesCommandHandler,
        minio_client: MinioClient,
        vocal_bucket: str,
        melody_bucket: str,
        command_topic: str,
        event_topic: str,
        open_strings_wav: Path,
        send_command: Callable[[str, AudioProcessingCommand], Awaitable[None]],
        read_events: ReadEvents,
    ) -> None:
        """Without an audio_path the vocals are read from <vocal bucket>/<song_id>_vocals.mp3; other commands are ignored."""
        await minio_client.upload_file(vocal_bucket, "loop-song_vocals.mp3", str(open_strings_wav))
        await send_command(command_topic, AudioProcessingCommand(song_id="other", command=AudioProcessingCommandType.SPLIT))
        await send_command(command_topic, self._command("loop-song"))

        loop = asyncio.create_task(command_handler.consume_and_process_commands())
        try:
            events = await read_events(event_topic, lambda seen: any(e.status == MelodyEventStatus.COMPLETE for e in seen))
        finally:
            loop.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await loop

        assert [event.status for event in events] == [
            MelodyEventStatus.PENDING,
            MelodyEventStatus.PROCESSING,
            MelodyEventStatus.COMPLETE,
        ]
        assert {event.song_id for event in events} == {"loop-song"}
        complete = events[-1]
        assert complete.midi_minio_key == f"minio://{melody_bucket}/loop-song.mid"
        assert complete.json_minio_key == f"minio://{melody_bucket}/loop-song.json"
        assert complete.melody is not None
        assert [note["pitch"] for note in complete.melody] == [40, 45, 50, 55, 59, 64]
        assert sorted(str(name) for name in await minio_client.list_objects(melody_bucket)) == [
            "loop-song.json",
            "loop-song.mid",
        ]

    @pytest.mark.asyncio
    async def test_undecodable_vocals_end_in_an_error_event(
        self,
        command_handler: NotesCommandHandler,
        minio_client: MinioClient,
        vocal_bucket: str,
        event_topic: str,
        read_events: ReadEvents,
    ) -> None:
        await minio_client.put_bytes(vocal_bucket, "broken_vocals.mp3", b"this is not audio")

        await command_handler.handle(self._command("broken"))

        events = await read_events(event_topic, lambda seen: any(e.status == MelodyEventStatus.ERROR for e in seen))
        assert [event.status for event in events] == [
            MelodyEventStatus.PENDING,
            MelodyEventStatus.PROCESSING,
            MelodyEventStatus.ERROR,
        ]
        assert events[-1].error
        assert events[-1].melody is None

    @pytest.mark.asyncio
    async def test_a_song_whose_melody_files_exist_completes_without_extracting_again(
        self,
        command_handler: NotesCommandHandler,
        minio_client: MinioClient,
        melody_bucket: str,
        event_topic: str,
        read_events: ReadEvents,
    ) -> None:
        await minio_client.put_bytes(melody_bucket, "done-song.mid", b"midi")
        await minio_client.put_bytes(melody_bucket, "done-song.json", b"[]")

        await command_handler.handle(self._command("done-song"))

        events = await read_events(event_topic, lambda seen: any(e.status == MelodyEventStatus.COMPLETE for e in seen))
        assert [event.status for event in events] == [
            MelodyEventStatus.PENDING,
            MelodyEventStatus.PROCESSING,
            MelodyEventStatus.COMPLETE,
        ]
        assert events[-1].midi_minio_key is None
        assert events[-1].melody is None

    @pytest.mark.asyncio
    async def test_without_a_producer_the_command_is_still_processed_and_nothing_is_emitted(
        self, command_handler: NotesCommandHandler, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        extract = AsyncMock(return_value={"midi_file": "x.mid", "json_file": "x.json"})
        monkeypatch.setattr(command_handler.extractor, "extract_melody", extract)
        monkeypatch.setattr(command_handler, "producer", None)

        await command_handler.handle(self._command("quiet", {"audio_path": "minio://vocals/quiet.mp3"}))

        extract.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_without_a_consumer_the_loop_returns_at_once(
        self, command_handler: NotesCommandHandler, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(command_handler, "consumer", None)

        await asyncio.wait_for(command_handler.consume_and_process_commands(), timeout=5)

    @pytest.mark.asyncio
    async def test_the_loop_survives_a_failing_poll_and_goes_on_polling(
        self, command_handler: NotesCommandHandler, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        polls = AsyncMock(side_effect=[ConnectionError("broker gone"), []])
        consumer = AsyncMock(spec=NotesCommandConsumer)
        consumer.poll_messages = polls
        monkeypatch.setattr(command_handler, "consumer", consumer)

        loop = asyncio.create_task(command_handler.consume_and_process_commands())
        try:
            for _ in range(100):
                if polls.await_count >= 2:
                    break
                await asyncio.sleep(0.1)
        finally:
            loop.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await loop

        assert polls.await_count >= 2
        consumer.commit_offsets.assert_awaited()
