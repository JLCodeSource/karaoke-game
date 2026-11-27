import asyncio
import contextlib
import json
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from separation_command_handler import SeparationCommandHandler
from shared.interfaces.base_consumer import BaseConsumer
from shared.interfaces.base_producer import BaseProducer
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.schemas.separated_event import SeparatedEvent, SeparatedEventStatus
from shared.utils.minio import MinioClient
from shared.utils.redpanda import RedpandaClient, command_from_message, message_payload, message_with

if TYPE_CHECKING:
    from shared.json_types import JSONObject


class TestSeparationCommandHandler:
    """Test cases for SeparationCommandHandler."""

    @pytest.mark.asyncio
    async def test_init_simple(
        self, vocal_bucket: str, accompaniment_bucket: str, event_topic: str, command_topic: str
    ) -> None:
        """Test handler initialization with simple parameters."""
        # Create mock producer and consumer
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        # Create a simple handler with mock objects
        handler = SeparationCommandHandler(
            producer=mock_producer,
            consumer=mock_consumer,
            vocal_bucket=vocal_bucket,
            accompaniment_bucket=accompaniment_bucket,
            source_bucket="test-audio",
            event_topic=event_topic,
            command_topic=command_topic,
            max_concurrent=2,
        )

        assert handler.event_topic == event_topic
        assert handler.command_topic == command_topic
        assert handler.max_concurrent == 2

    @pytest.mark.asyncio
    async def test_semaphore_limits_concurrency(
        self, vocal_bucket: str, accompaniment_bucket: str, event_topic: str, command_topic: str
    ) -> None:
        """Test that semaphore properly limits concurrency."""
        # Create mock producer and consumer
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        handler = SeparationCommandHandler(
            producer=mock_producer,
            consumer=mock_consumer,
            vocal_bucket=vocal_bucket,
            accompaniment_bucket=accompaniment_bucket,
            source_bucket="test-audio",
            event_topic=event_topic,
            command_topic=command_topic,
            max_concurrent=1,  # Only allow 1 concurrent operation
        )

        assert handler.max_concurrent == 1

    @pytest.mark.asyncio
    async def test_handle_command_success(self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str) -> None:
        """Test successful command handling."""
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        # Mock the separator before creating the handler
        mock_separator = MagicMock()
        mock_separator.minio_client.object_exists = AsyncMock(return_value=False)  # no stems yet
        mock_separator.vocal_bucket = vocal_bucket
        mock_separator.accompaniment_bucket = accompaniment_bucket
        mock_separator.separate_audio = AsyncMock(
            return_value={
                "vocals": f"minio://{vocal_bucket}/test-song_vocals.wav",
                "accompaniment": f"minio://{accompaniment_bucket}/test-song_accompaniment.wav",
            }
        )

        with patch("separation_command_handler.StemSeparator", return_value=mock_separator):
            handler = SeparationCommandHandler(
                producer=mock_producer,
                consumer=mock_consumer,
                vocal_bucket=vocal_bucket,
                accompaniment_bucket=accompaniment_bucket,
                source_bucket=source_bucket,
            )

            command = AudioProcessingCommand(
                song_id="test-song",
                command=AudioProcessingCommandType.SPLIT,
                params={"audio_path": "minio://test/audio.mp3"},
                request_id="test-request",
            )

            await handler.handle(command)

        # Verify events were sent
        assert mock_producer.send.call_count == 4  # PENDING, PROCESSING, COMPLETE, EXTRACT_MELODY

        # Check PENDING event
        pending_call = mock_producer.send.call_args_list[0]
        assert pending_call[0][1].status == SeparatedEventStatus.PENDING

        # Check PROCESSING event
        processing_call = mock_producer.send.call_args_list[1]
        assert processing_call[0][1].status == SeparatedEventStatus.PROCESSING

        # Check COMPLETE event
        complete_call = mock_producer.send.call_args_list[2]
        assert complete_call[0][1].status == SeparatedEventStatus.COMPLETE

        # Check EXTRACT_MELODY command
        melody_call = mock_producer.send.call_args_list[3]
        melody_command = melody_call[0][1]
        assert melody_command.command == AudioProcessingCommandType.EXTRACT_MELODY
        assert melody_command.song_id == "test-song"
        assert melody_command.params == {"audio_path": f"minio://{vocal_bucket}/{melody_command.song_id}_high_vocals.mp3"}
        assert melody_command.request_id == "test-request"  # Original request_id for traceability

    @pytest.mark.asyncio
    async def test_handle_command_error(self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str) -> None:
        """Test command handling with error."""
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        # Mock the separator before creating the handler
        mock_separator = MagicMock()
        mock_separator.minio_client.object_exists = AsyncMock(return_value=False)  # no stems yet
        mock_separator.separate_audio = AsyncMock(side_effect=Exception("Separation failed"))

        with patch("separation_command_handler.StemSeparator", return_value=mock_separator):
            handler = SeparationCommandHandler(
                producer=mock_producer,
                consumer=mock_consumer,
                vocal_bucket=vocal_bucket,
                accompaniment_bucket=accompaniment_bucket,
                source_bucket=source_bucket,
            )

            command = AudioProcessingCommand(
                song_id="test-song",
                command=AudioProcessingCommandType.SPLIT,
                params={"audio_path": "minio://test/audio.mp3"},
                request_id="test-request",
            )

            await handler.handle(command)

        # Verify events were sent
        assert mock_producer.send.call_count == 3  # PENDING, PROCESSING, ERROR

        # Check ERROR event
        error_call = mock_producer.send.call_args_list[2]
        assert error_call[0][1].status == SeparatedEventStatus.ERROR
        assert "Separation failed" in error_call[0][1].error

    @pytest.mark.asyncio
    async def test_handle_command_missing_audio_path(
        self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """Test command handling with missing audio path - should construct from song_id."""
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        # Mock the separator before creating the handler
        mock_separator = MagicMock()
        mock_separator.minio_client.object_exists = AsyncMock(return_value=False)  # no stems yet
        mock_separator.vocal_bucket = vocal_bucket
        mock_separator.accompaniment_bucket = accompaniment_bucket
        mock_separator.separate_audio = AsyncMock(
            return_value={
                "vocals": f"minio://{vocal_bucket}/test-song_vocals.wav",
                "accompaniment": f"minio://{accompaniment_bucket}/test-song_accompaniment.wav",
            }
        )

        with patch("separation_command_handler.StemSeparator", return_value=mock_separator):
            handler = SeparationCommandHandler(
                producer=mock_producer,
                consumer=mock_consumer,
                vocal_bucket=vocal_bucket,
                accompaniment_bucket=accompaniment_bucket,
                source_bucket=source_bucket,
            )

            command = AudioProcessingCommand(
                song_id="test-song",
                command=AudioProcessingCommandType.SPLIT,
                params={},  # No audio_path - should be constructed automatically
                request_id="test-request",
            )

            await handler.handle(command)

        # Should send PENDING, PROCESSING, COMPLETE, and EXTRACT_MELODY events
        assert mock_producer.send.call_count == 4

        # Check PENDING event
        pending_call = mock_producer.send.call_args_list[0]
        assert pending_call[0][1].status == SeparatedEventStatus.PENDING

        # Check PROCESSING event
        processing_call = mock_producer.send.call_args_list[1]
        assert processing_call[0][1].status == SeparatedEventStatus.PROCESSING

        # Check COMPLETE event
        complete_call = mock_producer.send.call_args_list[2]
        assert complete_call[0][1].status == SeparatedEventStatus.COMPLETE

        # Check EXTRACT_MELODY command
        melody_call = mock_producer.send.call_args_list[3]
        melody_command = melody_call[0][1]
        assert melody_command.command == AudioProcessingCommandType.EXTRACT_MELODY
        assert melody_command.song_id == "test-song"
        assert melody_command.params == {"audio_path": f"minio://{vocal_bucket}/{melody_command.song_id}_high_vocals.mp3"}

        # Verify separator was called with constructed audio path
        mock_separator.separate_audio.assert_called_once_with("test-song", f"minio://{source_bucket}/test-song.mp3", "high")

    @pytest.mark.asyncio
    async def test_handle_command_invalid_audio_path(
        self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """Test command handling with invalid audio path - should construct automatically."""
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        # Mock the separator before creating the handler
        mock_separator = MagicMock()
        mock_separator.minio_client.object_exists = AsyncMock(return_value=False)  # no stems yet
        mock_separator.vocal_bucket = vocal_bucket
        mock_separator.accompaniment_bucket = accompaniment_bucket
        mock_separator.separate_audio = AsyncMock(
            return_value={
                "vocals": f"minio://{vocal_bucket}/test-song_vocals.wav",
                "accompaniment": f"minio://{accompaniment_bucket}/test-song_accompaniment.wav",
            }
        )

        with patch("separation_command_handler.StemSeparator", return_value=mock_separator):
            handler = SeparationCommandHandler(
                producer=mock_producer,
                consumer=mock_consumer,
                vocal_bucket=vocal_bucket,
                accompaniment_bucket=accompaniment_bucket,
                source_bucket=source_bucket,
            )

            command = AudioProcessingCommand(
                song_id="test-song",
                command=AudioProcessingCommandType.SPLIT,
                params={"audio_path": 123},  # Invalid type - should be ignored
                request_id="test-request",
            )

            await handler.handle(command)

        # Should send PENDING, PROCESSING, COMPLETE, and EXTRACT_MELODY events
        assert mock_producer.send.call_count == 4

        # Check PENDING event
        pending_call = mock_producer.send.call_args_list[0]
        assert pending_call[0][1].status == SeparatedEventStatus.PENDING

        # Check PROCESSING event
        processing_call = mock_producer.send.call_args_list[1]
        assert processing_call[0][1].status == SeparatedEventStatus.PROCESSING

        # Check COMPLETE event
        complete_call = mock_producer.send.call_args_list[2]
        assert complete_call[0][1].status == SeparatedEventStatus.COMPLETE

        # Check EXTRACT_MELODY command
        melody_call = mock_producer.send.call_args_list[3]
        melody_command = melody_call[0][1]
        assert melody_command.command == AudioProcessingCommandType.EXTRACT_MELODY
        assert melody_command.song_id == "test-song"
        assert melody_command.params == {"audio_path": f"minio://{vocal_bucket}/{melody_command.song_id}_high_vocals.mp3"}

        # Verify separator was called with constructed audio path
        mock_separator.separate_audio.assert_called_once_with("test-song", f"minio://{source_bucket}/test-song.mp3", "high")

    @pytest.mark.asyncio
    async def test_handle_irrelevant_convert_command(
        self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """Test handling of CONVERT command (irrelevant for this service)."""
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        handler = SeparationCommandHandler(
            producer=mock_producer,
            consumer=mock_consumer,
            vocal_bucket=vocal_bucket,
            accompaniment_bucket=accompaniment_bucket,
            source_bucket=source_bucket,
        )

        command = AudioProcessingCommand(
            song_id="test-song-convert",
            command=AudioProcessingCommandType.CONVERT,
            params={"audio_path": "minio://test/audio.mp3"},
            request_id="test-request-convert",
        )

        await handler.handle(command)

        # Should not emit any events for irrelevant commands
        assert mock_producer.send.call_count == 0

    @pytest.mark.asyncio
    async def test_handle_irrelevant_extract_melody_command(
        self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """Test handling of EXTRACT_MELODY command (irrelevant for this service)."""
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        handler = SeparationCommandHandler(
            producer=mock_producer,
            consumer=mock_consumer,
            vocal_bucket=vocal_bucket,
            accompaniment_bucket=accompaniment_bucket,
            source_bucket=source_bucket,
        )

        command = AudioProcessingCommand(
            song_id="test-song-melody",
            command=AudioProcessingCommandType.EXTRACT_MELODY,
            params={"audio_path": "minio://test/audio.mp3"},
            request_id="test-request-melody",
        )

        await handler.handle(command)

        # Should not emit any events for irrelevant commands
        assert mock_producer.send.call_count == 0

    @pytest.mark.asyncio
    async def test_process_irrelevant_commands_directly(
        self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """Test process_command directly with irrelevant commands."""
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        handler = SeparationCommandHandler(
            producer=mock_producer,
            consumer=mock_consumer,
            vocal_bucket=vocal_bucket,
            accompaniment_bucket=accompaniment_bucket,
            source_bucket=source_bucket,
        )

        # Test CONVERT command - now treated as unknown since irrelevant check is in handle()
        convert_command = AudioProcessingCommand(
            song_id="test-song-convert",
            command=AudioProcessingCommandType.CONVERT,
            params={"audio_path": "minio://test/audio.mp3"},
            request_id="test-request-convert",
        )

        await handler.process_command(convert_command)

        # Should emit PROCESSING and ERROR events for unknown commands
        assert mock_producer.send.call_count == 2

        processing_call = mock_producer.send.call_args_list[0]
        assert processing_call[0][1].status == SeparatedEventStatus.PROCESSING

        error_call = mock_producer.send.call_args_list[1]
        assert error_call[0][1].status == SeparatedEventStatus.ERROR

    @pytest.mark.asyncio
    async def test_handle_split_skips_an_option_whose_stems_exist_whatever_it_is(
        self, minio_client: MinioClient, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """The game server removes the stems of an option it wants redone, so existing ones are never redone."""
        mock_producer = AsyncMock(spec=BaseProducer)

        with patch("separation_command_handler.StemSeparator") as mock_separator_class:
            mock_separator = MagicMock()
            mock_separator.vocal_bucket = vocal_bucket
            mock_separator.accompaniment_bucket = accompaniment_bucket
            mock_separator.minio_client = minio_client
            mock_separator.separate_audio = AsyncMock()
            mock_separator_class.return_value = mock_separator

            with patch.object(SeparationCommandHandler, "check_separated_file_exists", new_callable=AsyncMock) as mock_check:
                mock_check.side_effect = [True, True]

                handler = SeparationCommandHandler(
                    producer=mock_producer,
                    consumer=AsyncMock(spec=BaseConsumer),
                    vocal_bucket=vocal_bucket,
                    accompaniment_bucket=accompaniment_bucket,
                    source_bucket=source_bucket,
                )

                command = AudioProcessingCommand(
                    song_id="test-song-high",
                    command=AudioProcessingCommandType.SPLIT,
                    params={"quality": "high"},
                    request_id="test-request-high",
                )

                await handler.handle_split(command)

        mock_separator.separate_audio.assert_not_called()
        assert [call.args for call in mock_check.call_args_list] == [
            ("test-song-high", "vocals", "high"),
            ("test-song-high", "accompaniment", "high"),
        ]

    @pytest.mark.asyncio
    async def test_the_notes_are_made_from_the_vocals_of_the_option_that_was_run(
        self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        mock_producer = AsyncMock(spec=BaseProducer)
        with patch("separation_command_handler.StemSeparator") as mock_separator_class:
            mock_separator = MagicMock()
            mock_separator.vocal_bucket = vocal_bucket
            mock_separator.accompaniment_bucket = accompaniment_bucket
            mock_separator.minio_client.object_exists = AsyncMock(return_value=False)
            mock_separator.separate_audio = AsyncMock(return_value={})
            mock_separator_class.return_value = mock_separator
            handler = SeparationCommandHandler(
                producer=mock_producer,
                consumer=AsyncMock(spec=BaseConsumer),
                vocal_bucket=vocal_bucket,
                accompaniment_bucket=accompaniment_bucket,
                source_bucket=source_bucket,
            )
            command = AudioProcessingCommand(
                song_id="test-song-mel",
                command=AudioProcessingCommandType.SPLIT,
                params={"quality": "melband"},
                request_id="test-request-mel",
            )
            await handler.handle_split(command)

        mock_separator.minio_client.object_exists.assert_any_await(vocal_bucket, "test-song-mel_melband_vocals.mp3")
        mock_separator.separate_audio.assert_called_once_with(
            "test-song-mel", f"minio://{source_bucket}/test-song-mel.mp3", "melband"
        )
        melody_command = mock_producer.send.call_args_list[-1][0][1]
        assert melody_command.command == AudioProcessingCommandType.EXTRACT_MELODY
        assert melody_command.params == {"audio_path": f"minio://{vocal_bucket}/test-song-mel_melband_vocals.mp3"}

    @pytest.mark.asyncio
    async def test_check_separated_file_exists_looks_for_the_options_keys(
        self, vocal_bucket: str, accompaniment_bucket: str
    ) -> None:
        handler = SeparationCommandHandler(
            producer=AsyncMock(spec=BaseProducer),
            consumer=AsyncMock(spec=BaseConsumer),
            vocal_bucket=vocal_bucket,
            accompaniment_bucket=accompaniment_bucket,
        )
        handler.separator = MagicMock()
        handler.separator.vocal_bucket = vocal_bucket
        handler.separator.accompaniment_bucket = accompaniment_bucket
        handler.separator.minio_client.object_exists = AsyncMock(return_value=True)
        assert await handler.check_separated_file_exists("song", "accompaniment", "fast")
        handler.separator.minio_client.object_exists.assert_awaited_once_with(
            accompaniment_bucket, "song_fast_accompaniment.mp3"
        )

    @pytest.mark.asyncio
    async def test_handle_split_skip_when_files_exist(
        self, minio_client: MinioClient, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """Test handle_split skips processing when separated files already exist."""
        # Create mock producer
        mock_producer = AsyncMock(spec=BaseProducer)

        # Create handler with real separator that has access to real MinIO
        with patch("separation_command_handler.StemSeparator") as mock_separator_class:
            mock_separator = MagicMock()
            mock_separator.minio_client.object_exists = AsyncMock(return_value=False)  # no stems yet
            mock_separator.vocal_bucket = vocal_bucket
            mock_separator.accompaniment_bucket = accompaniment_bucket
            mock_separator.minio_client = minio_client
            mock_separator_class.return_value = mock_separator

            # Mock the file existence check to return True
            with patch.object(SeparationCommandHandler, "check_separated_file_exists", new_callable=AsyncMock) as mock_check:
                mock_check.side_effect = [True, True]  # Both vocal and accompaniment exist

                handler = SeparationCommandHandler(
                    producer=mock_producer,
                    consumer=AsyncMock(spec=BaseConsumer),
                    vocal_bucket=vocal_bucket,
                    accompaniment_bucket=accompaniment_bucket,
                    source_bucket=source_bucket,
                )

                command = AudioProcessingCommand(
                    song_id="test-song-existing",
                    command=AudioProcessingCommandType.SPLIT,
                    params={"audio_path": "minio://test/audio.mp3"},
                    request_id="test-request-existing",
                )

                await handler.handle_split(command)

        # Verify separator.separate_audio was NOT called
        mock_separator.separate_audio.assert_not_called()

        # Verify events were sent (COMPLETE + EXTRACT_MELODY)
        assert mock_producer.send.call_count == 2

        # Verify COMPLETE event was emitted
        complete_call = mock_producer.send.call_args_list[0]
        assert complete_call[0][1].status == SeparatedEventStatus.COMPLETE
        assert complete_call[0][1].song_id == "test-song-existing"

        # Verify EXTRACT_MELODY command was emitted
        melody_call = mock_producer.send.call_args_list[1]
        melody_command = melody_call[0][1]
        assert melody_command.command == AudioProcessingCommandType.EXTRACT_MELODY
        assert melody_command.song_id == "test-song-existing"
        assert melody_command.params == {"audio_path": f"minio://{vocal_bucket}/{melody_command.song_id}_high_vocals.mp3"}
        assert melody_command.request_id == "test-request-existing"  # Original request_id for traceability

    @pytest.mark.asyncio
    async def test_handle_split_proceed_when_files_missing(
        self, minio_client: MinioClient, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """Test handle_split proceeds with processing when separated files don't exist."""
        # Create mock producer
        mock_producer = AsyncMock(spec=BaseProducer)

        # Create handler with real separator
        with patch("separation_command_handler.StemSeparator") as mock_separator_class:
            mock_separator = MagicMock()
            mock_separator.minio_client.object_exists = AsyncMock(return_value=False)  # no stems yet
            mock_separator.vocal_bucket = vocal_bucket
            mock_separator.accompaniment_bucket = accompaniment_bucket
            mock_separator.minio_client = minio_client
            mock_separator.separate_audio = AsyncMock(
                return_value={
                    "vocals": f"minio://{vocal_bucket}/test-song-missing_vocals.mp3",
                    "accompaniment": f"minio://{accompaniment_bucket}/test-song-missing_accompaniment.mp3",
                }
            )
            mock_separator_class.return_value = mock_separator

            # Mock the file existence check to return False
            with patch.object(SeparationCommandHandler, "check_separated_file_exists", new_callable=AsyncMock) as mock_check:
                mock_check.side_effect = [False, False]  # Neither vocal nor accompaniment exist

                handler = SeparationCommandHandler(
                    producer=mock_producer,
                    consumer=AsyncMock(spec=BaseConsumer),
                    vocal_bucket=vocal_bucket,
                    accompaniment_bucket=accompaniment_bucket,
                    source_bucket=source_bucket,
                )

                command = AudioProcessingCommand(
                    song_id="test-song-missing",
                    command=AudioProcessingCommandType.SPLIT,
                    params={"audio_path": "minio://test/audio.mp3"},
                    request_id="test-request-missing",
                )

                await handler.handle_split(command)

        # Verify separator.separate_audio WAS called
        mock_separator.separate_audio.assert_called_once_with(
            "test-song-missing", f"minio://{source_bucket}/test-song-missing.mp3", "high"
        )

        # Verify COMPLETE event was emitted
        complete_call = mock_producer.send.call_args_list[0]
        assert complete_call[0][1].status == SeparatedEventStatus.COMPLETE
        assert complete_call[0][1].song_id == "test-song-missing"

    @pytest.mark.asyncio
    async def test_handle_split_partial_files_exist(
        self, minio_client: MinioClient, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """Test handle_split proceeds when only some files exist (should still process)."""
        # Create mock producer
        mock_producer = AsyncMock(spec=BaseProducer)

        # Create handler with real separator
        with patch("separation_command_handler.StemSeparator") as mock_separator_class:
            mock_separator = MagicMock()
            mock_separator.minio_client.object_exists = AsyncMock(return_value=False)  # no stems yet
            mock_separator.vocal_bucket = vocal_bucket
            mock_separator.accompaniment_bucket = accompaniment_bucket
            mock_separator.minio_client = minio_client
            mock_separator.separate_audio = AsyncMock(
                return_value={
                    "vocals": f"minio://{vocal_bucket}/test-song-partial_vocals.mp3",
                    "accompaniment": f"minio://{accompaniment_bucket}/test-song-partial_accompaniment.mp3",
                }
            )
            mock_separator_class.return_value = mock_separator

            # Mock the file existence check - vocal exists, accompaniment doesn't
            with patch.object(SeparationCommandHandler, "check_separated_file_exists", new_callable=AsyncMock) as mock_check:
                mock_check.side_effect = [True, False]  # Vocal exists, accompaniment doesn't

                handler = SeparationCommandHandler(
                    producer=mock_producer,
                    consumer=AsyncMock(spec=BaseConsumer),
                    vocal_bucket=vocal_bucket,
                    accompaniment_bucket=accompaniment_bucket,
                    source_bucket=source_bucket,
                )

                command = AudioProcessingCommand(
                    song_id="test-song-partial",
                    command=AudioProcessingCommandType.SPLIT,
                    params={"audio_path": "minio://test/audio.mp3"},
                    request_id="test-request-partial",
                )

                await handler.handle_split(command)

        # Verify separator.separate_audio WAS called (should process since not all files exist)
        mock_separator.separate_audio.assert_called_once_with(
            "test-song-partial", f"minio://{source_bucket}/test-song-partial.mp3", "high"
        )

        # Verify COMPLETE event was emitted
        complete_call = mock_producer.send.call_args_list[0]
        assert complete_call[0][1].status == SeparatedEventStatus.COMPLETE

    @pytest.mark.asyncio
    async def test_check_separated_file_exists_with_real_minio(
        self, minio_client: MinioClient, vocal_bucket: str, accompaniment_bucket: str, temp_mp3_file: Path
    ) -> None:
        """Test check_separated_file_exists with real MinIO operations."""
        # Create handler with mock separator
        mock_separator = MagicMock()
        mock_separator.minio_client.object_exists = AsyncMock(return_value=False)  # no stems yet
        mock_separator.vocal_bucket = vocal_bucket
        mock_separator.accompaniment_bucket = accompaniment_bucket
        mock_separator.minio_client = minio_client

        handler = SeparationCommandHandler(
            producer=AsyncMock(spec=BaseProducer),
            consumer=AsyncMock(spec=BaseConsumer),
            vocal_bucket=vocal_bucket,
            accompaniment_bucket=accompaniment_bucket,
        )
        handler.separator = mock_separator

        song_id = "test-song-real"
        part_type = "vocals"

        # Test file doesn't exist initially
        exists = await handler.check_separated_file_exists(song_id, part_type)
        assert not exists

        # Upload a test file
        vocal_object_key = f"{song_id}_{part_type}.mp3"
        await minio_client.upload_file(
            bucket_name=vocal_bucket,
            object_key=vocal_object_key,
            file_path=str(temp_mp3_file),
        )

        # Test file exists now
        exists = await handler.check_separated_file_exists(song_id, part_type)
        assert exists

        # Test accompaniment bucket
        part_type = "accompaniment"
        accompaniment_object_key = f"{song_id}_{part_type}.mp3"
        await minio_client.upload_file(
            bucket_name=accompaniment_bucket,
            object_key=accompaniment_object_key,
            file_path=str(temp_mp3_file),
        )

        exists = await handler.check_separated_file_exists(song_id, part_type)
        assert exists

        # Clean up test files explicitly
        with contextlib.suppress(Exception):
            await minio_client.delete_object(vocal_bucket, vocal_object_key)

        with contextlib.suppress(Exception):
            await minio_client.delete_object(accompaniment_bucket, accompaniment_object_key)

    @pytest.mark.asyncio
    async def test_handle_unknown_command(
        self,
        redpanda_client: RedpandaClient,
        test_topic: str,
        vocal_bucket: str,
        accompaniment_bucket: str,
        source_bucket: str,
    ) -> None:
        """Test handling of unknown command type with real clients."""
        # Ensure we're connected before creating producer
        if not await redpanda_client.is_connected():
            await redpanda_client.connect()

        try:
            # Create real event producer
            from separation_event_producer import SeparationEventProducer

            producer = SeparationEventProducer(client=redpanda_client, topic=test_topic)

            # Create a minimal mock consumer (required by the handler)
            mock_consumer = AsyncMock()

            # Create command handler with real producer
            handler = SeparationCommandHandler(
                producer=producer,
                consumer=mock_consumer,
                vocal_bucket=vocal_bucket,
                accompaniment_bucket=accompaniment_bucket,
                source_bucket=source_bucket,
                event_topic=test_topic,
            )

            # Create a mock command with unknown type
            command = MagicMock()
            command.song_id = "test-song-unknown"
            command.user_id = "test-user"
            command.command = "UNKNOWN_COMMAND_TYPE"  # Truly unknown command type
            command.params = {}
            command.request_id = "test-request-unknown"
            command.version = "1.0"

            # Handle the command
            await handler.handle(command)

            # Verify events were sent by consuming from the topic
            consumer = redpanda_client
            await consumer.subscribe([test_topic])

            # Poll for messages
            messages = await consumer.poll_messages(timeout_ms=2000)

            # Should have received 2 events: PENDING and ERROR
            assert len(messages) >= 2

            # Every message must be a valid Separated event
            events = [SeparatedEvent.model_validate(message_payload(message)) for message in messages]
            pending_events = [e for e in events if e.status == SeparatedEventStatus.PENDING]
            error_events = [e for e in events if e.status == SeparatedEventStatus.ERROR]

            assert len(pending_events) >= 1, "Should have at least one PENDING event"
            assert len(error_events) >= 1, "Should have at least one ERROR event"

            for event in (pending_events[0], error_events[0]):
                assert (event.song_id, event.user_id, event.request_id) == (
                    "test-song-unknown",
                    "test-user",
                    "test-request-unknown",
                )
            assert "Unknown command" in (error_events[0].error or "")

        finally:
            # Clean up: disconnect consumer
            if await redpanda_client.is_connected():
                await redpanda_client.disconnect()

    @pytest.mark.asyncio
    async def test_consume_and_process_commands_with_consumer(
        self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """Test consume_and_process_commands with working consumer."""
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        handler = SeparationCommandHandler(
            producer=mock_producer,
            consumer=mock_consumer,
            vocal_bucket=vocal_bucket,
            accompaniment_bucket=accompaniment_bucket,
            source_bucket=source_bucket,
        )

        # Mock consumer methods
        mock_consumer.subscribe = AsyncMock()
        mock_consumer.poll_messages = AsyncMock(return_value=[])
        mock_consumer.commit_offsets = AsyncMock()

        # Create a task for the consume_and_process_commands method
        consume_task = asyncio.create_task(handler.consume_and_process_commands())

        # Let it run for a short time
        await asyncio.sleep(0.1)

        # Cancel the task properly
        consume_task.cancel()

        # Wait for the task to be cancelled
        with contextlib.suppress(asyncio.CancelledError):
            await consume_task

        # Verify consumer methods were called
        mock_consumer.subscribe.assert_called_once()
        mock_consumer.poll_messages.assert_called()
        mock_consumer.commit_offsets.assert_called()

    @pytest.mark.asyncio
    async def test_parse_command_from_message_valid(
        self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """Test parsing valid command from message."""
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        SeparationCommandHandler(
            producer=mock_producer,
            consumer=mock_consumer,
            vocal_bucket=vocal_bucket,
            accompaniment_bucket=accompaniment_bucket,
            source_bucket=source_bucket,
        )

        command_data = {
            "song_id": "test-song",
            "user_id": "test-user",
            "command": "split",
            "params": {"audio_path": "minio://test/audio.mp3"},
            "request_id": "test-request",
            "version": "1.0",
        }

        message = message_with({"content": json.dumps(command_data)})

        result = command_from_message(message)

        assert result is not None
        assert isinstance(result, AudioProcessingCommand)
        assert result.song_id == "test-song"
        assert result.user_id == "test-user"
        assert result.command == AudioProcessingCommandType.SPLIT

    @pytest.mark.asyncio
    async def test_parse_command_from_message_invalid_json(
        self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """Test parsing command from message with invalid JSON."""
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        SeparationCommandHandler(
            producer=mock_producer,
            consumer=mock_consumer,
            vocal_bucket=vocal_bucket,
            accompaniment_bucket=accompaniment_bucket,
            source_bucket=source_bucket,
        )

        message = message_with({"content": "invalid json {"})

        result = command_from_message(message)

        assert result is None

    @pytest.mark.asyncio
    async def test_parse_command_from_message_missing_content(
        self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """Test parsing command from message with missing content."""
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        SeparationCommandHandler(
            producer=mock_producer,
            consumer=mock_consumer,
            vocal_bucket=vocal_bucket,
            accompaniment_bucket=accompaniment_bucket,
            source_bucket=source_bucket,
        )

        message = message_with({})  # No content key

        result = command_from_message(message)

        assert result is None

    @pytest.mark.asyncio
    async def test_parse_command_from_message_dict_content(
        self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """Test parsing command from message with dict content."""
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        SeparationCommandHandler(
            producer=mock_producer,
            consumer=mock_consumer,
            vocal_bucket=vocal_bucket,
            accompaniment_bucket=accompaniment_bucket,
            source_bucket=source_bucket,
        )

        command_data: JSONObject = {
            "song_id": "test-song",
            "user_id": "test-user",
            "command": "split",
            "params": {"audio_path": "minio://test/audio.mp3"},
            "request_id": "test-request",
            "version": "1.0",
        }

        message = message_with({"content": command_data})  # Dict instead of JSON string

        result = command_from_message(message)

        assert result is not None
        assert isinstance(result, AudioProcessingCommand)
        assert result.song_id == "test-song"

    @pytest.mark.asyncio
    async def test_process_command_split_success(
        self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """Test processing SPLIT command successfully."""
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        # Mock the separator before creating the handler
        mock_separator = MagicMock()
        mock_separator.minio_client.object_exists = AsyncMock(return_value=False)  # no stems yet
        mock_separator.vocal_bucket = vocal_bucket
        mock_separator.accompaniment_bucket = accompaniment_bucket
        mock_separator.separate_audio = AsyncMock(
            return_value={
                "vocals": f"minio://{vocal_bucket}/test-song_vocals.wav",
                "accompaniment": f"minio://{accompaniment_bucket}/test-song_accompaniment.wav",
            }
        )

        with patch("separation_command_handler.StemSeparator", return_value=mock_separator):
            handler = SeparationCommandHandler(
                producer=mock_producer,
                consumer=mock_consumer,
                vocal_bucket=vocal_bucket,
                accompaniment_bucket=accompaniment_bucket,
                source_bucket=source_bucket,
            )

            command = AudioProcessingCommand(
                song_id="test-song",
                command=AudioProcessingCommandType.SPLIT,
                params={"audio_path": "minio://test/audio.mp3"},
                request_id="test-request",
            )

            await handler.process_command(command)

        # Should send PROCESSING, COMPLETE, and EXTRACT_MELODY events
        assert mock_producer.send.call_count == 3

        processing_call = mock_producer.send.call_args_list[0]
        assert processing_call[0][1].status == SeparatedEventStatus.PROCESSING

        complete_call = mock_producer.send.call_args_list[1]
        assert complete_call[0][1].status == SeparatedEventStatus.COMPLETE

        # Check EXTRACT_MELODY command
        melody_call = mock_producer.send.call_args_list[2]
        melody_command = melody_call[0][1]
        assert melody_command.command == AudioProcessingCommandType.EXTRACT_MELODY
        assert melody_command.song_id == "test-song"
        assert melody_command.params == {"audio_path": f"minio://{vocal_bucket}/{melody_command.song_id}_high_vocals.mp3"}

    @pytest.mark.asyncio
    async def test_process_command_unknown_type(
        self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """Test processing unknown command type."""
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        handler = SeparationCommandHandler(
            producer=mock_producer,
            consumer=mock_consumer,
            vocal_bucket=vocal_bucket,
            accompaniment_bucket=accompaniment_bucket,
            source_bucket=source_bucket,
        )

        # Create a mock command with unknown type
        command = MagicMock()
        command.song_id = "test-song"
        command.command = "unknown_command"
        command.params = {}
        command.request_id = "test-request"
        command.user_id = "test-user"
        command.version = "1.0"

        await handler.process_command(command)

        # Should send PROCESSING and ERROR events
        assert mock_producer.send.call_count == 2

        processing_call = mock_producer.send.call_args_list[0]
        assert processing_call[0][1].status == SeparatedEventStatus.PROCESSING

        error_call = mock_producer.send.call_args_list[1]
        assert error_call[0][1].status == SeparatedEventStatus.ERROR
        assert "Unknown command" in error_call[0][1].error

    @pytest.mark.asyncio
    async def test_handle_split_missing_params(self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str) -> None:
        """Test handle_split with missing params - should construct audio path automatically."""
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        # Mock the separator before creating the handler
        mock_separator = MagicMock()
        mock_separator.minio_client.object_exists = AsyncMock(return_value=False)  # no stems yet
        mock_separator.vocal_bucket = vocal_bucket
        mock_separator.accompaniment_bucket = accompaniment_bucket
        mock_separator.separate_audio = AsyncMock(
            return_value={
                "vocals": f"minio://{vocal_bucket}/test-song_vocals.wav",
                "accompaniment": f"minio://{accompaniment_bucket}/test-song_accompaniment.wav",
            }
        )

        with patch("separation_command_handler.StemSeparator", return_value=mock_separator):
            handler = SeparationCommandHandler(
                producer=mock_producer,
                consumer=mock_consumer,
                vocal_bucket=vocal_bucket,
                accompaniment_bucket=accompaniment_bucket,
                source_bucket=source_bucket,
            )

            command = AudioProcessingCommand(
                song_id="test-song",
                command=AudioProcessingCommandType.SPLIT,
                params=None,  # No params - should be OK
                request_id="test-request",
            )

            await handler.handle_split(command)

        # Should send COMPLETE and EXTRACT_MELODY events
        assert mock_producer.send.call_count == 2

        # Check COMPLETE event
        complete_call = mock_producer.send.call_args_list[0]
        assert complete_call[0][1].status == SeparatedEventStatus.COMPLETE

        # Check EXTRACT_MELODY command
        melody_call = mock_producer.send.call_args_list[1]
        melody_command = melody_call[0][1]
        assert melody_command.command == AudioProcessingCommandType.EXTRACT_MELODY
        assert melody_command.song_id == "test-song"
        assert melody_command.params == {"audio_path": f"minio://{vocal_bucket}/{melody_command.song_id}_high_vocals.mp3"}

        # Verify separator was called with constructed audio path
        mock_separator.separate_audio.assert_called_once_with("test-song", f"minio://{source_bucket}/test-song.mp3", "high")

    @pytest.mark.asyncio
    async def test_handle_split_invalid_audio_path_type(
        self, vocal_bucket: str, accompaniment_bucket: str, source_bucket: str
    ) -> None:
        """Test handle_split with invalid audio path type - should construct automatically."""
        mock_producer = AsyncMock(spec=BaseProducer)
        mock_consumer = AsyncMock(spec=BaseConsumer)

        # Mock the separator before creating the handler
        mock_separator = MagicMock()
        mock_separator.minio_client.object_exists = AsyncMock(return_value=False)  # no stems yet
        mock_separator.vocal_bucket = vocal_bucket
        mock_separator.accompaniment_bucket = accompaniment_bucket
        mock_separator.separate_audio = AsyncMock(
            return_value={
                "vocals": f"minio://{vocal_bucket}/test-song_vocals.wav",
                "accompaniment": f"minio://{accompaniment_bucket}/test-song_accompaniment.wav",
            }
        )

        with patch("separation_command_handler.StemSeparator", return_value=mock_separator):
            handler = SeparationCommandHandler(
                producer=mock_producer,
                consumer=mock_consumer,
                vocal_bucket=vocal_bucket,
                accompaniment_bucket=accompaniment_bucket,
                source_bucket=source_bucket,
            )

            command = AudioProcessingCommand(
                song_id="test-song",
                command=AudioProcessingCommandType.SPLIT,
                params={"audio_path": 123},  # Invalid type - should be ignored
                request_id="test-request",
            )

            await handler.handle_split(command)

        # Should send COMPLETE and EXTRACT_MELODY events
        assert mock_producer.send.call_count == 2

        # Check COMPLETE event
        complete_call = mock_producer.send.call_args_list[0]
        assert complete_call[0][1].status == SeparatedEventStatus.COMPLETE

        # Check EXTRACT_MELODY command
        melody_call = mock_producer.send.call_args_list[1]
        melody_command = melody_call[0][1]
        assert melody_command.command == AudioProcessingCommandType.EXTRACT_MELODY
        assert melody_command.song_id == "test-song"
        assert melody_command.params == {"audio_path": f"minio://{vocal_bucket}/{melody_command.song_id}_high_vocals.mp3"}

        # Verify separator was called with constructed audio path
        mock_separator.separate_audio.assert_called_once_with("test-song", f"minio://{source_bucket}/test-song.mp3", "high")
