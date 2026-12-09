"""The separation service logs ids, sizes and kinds: never a file path, a bucket key or a whole message."""
# ruff: noqa: SLF001 - a message handler's private step is where the log line is

import asyncio
import logging
import os
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from separation_command_handler import SeparationCommandHandler
from separation_engine import SeparationEngine, SeparationError
from separation_event_producer import SeparationEventProducer
from shared.interfaces.base_consumer import BaseConsumer
from shared.interfaces.base_producer import BaseProducer
from shared.schemas.separated_event import SeparatedEvent, SeparatedEventStatus
from shared.testing.logs import logged, text_of  # noqa: F401 - logged is a fixture, found by name
from shared.utils.redpanda import RedpandaClient, message_with
from stem_separator import StemSeparationError, StemSeparator

PRIVATE = "private-folder-name"
SONG = "tune-one"


def assert_hides(said: str, *hidden: str) -> None:
    for text in hidden:
        assert text not in said, f"the log says {text!r}"


@pytest.mark.asyncio
async def test_an_upload_logs_the_part_not_the_path_or_key(
    stem_separator: StemSeparator,
    tmp_path: Path,
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    part = tmp_path / PRIVATE
    part.write_bytes(b"audio")
    with patch.object(stem_separator.minio_client, "upload_file", return_value=None):
        await stem_separator.upload_separated_part(SONG, str(part), stem_separator.vocal_bucket, "vocals")
    said = text_of(logged)
    assert "vocals" in said
    assert SONG in said
    assert_hides(said, PRIVATE, str(tmp_path), "minio://", stem_separator.vocal_bucket, f"{SONG}_vocals.mp3")


@pytest.mark.asyncio
async def test_a_fetch_from_storage_logs_a_size_not_where_it_went(
    stem_separator: StemSeparator,
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    async def download(_bucket: str, _key: str, path: str) -> None:
        Path(path).write_bytes(b"x" * 321)

    with patch.object(stem_separator.minio_client, "download_file", side_effect=download):
        temp_path = await stem_separator.get_local_audio_path(f"minio://source-bucket/{SONG}.mp3")
    os.unlink(temp_path)
    said = text_of(logged)
    assert "321" in said
    assert_hides(said, temp_path, tempfile.gettempdir(), "source-bucket", f"{SONG}.mp3")


@pytest.mark.asyncio
async def test_clean_up_logs_no_path_when_it_works_or_fails(
    stem_separator: StemSeparator,
    tmp_path: Path,
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    gone = tmp_path / PRIVATE
    gone.write_bytes(b"x")
    stuck = tmp_path / "stuck-folder-name"
    stuck.mkdir()
    with patch("stem_separator.os.unlink", side_effect=[None, OSError(f"cannot remove {stuck}")]):
        await stem_separator.cleanup_temp_files([str(gone), str(stuck)])
    said = text_of(logged)
    assert_hides(said, PRIVATE, "stuck-folder-name", str(tmp_path))


@pytest.mark.asyncio
async def test_a_finished_separation_logs_how_many_parts_not_where_they_are(
    stem_separator: StemSeparator,
    tmp_path: Path,
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    with (
        patch.object(stem_separator, "get_local_audio_path", return_value=str(tmp_path / PRIVATE)),
        patch.object(stem_separator, "perform_separation", return_value=(str(tmp_path / "v.wav"), str(tmp_path / "a.wav"))),
        patch.object(
            stem_separator, "upload_separated_part", side_effect=["minio://vocal-bucket/k1", "minio://acc-bucket/k2"]
        ),
        patch.object(stem_separator, "cleanup_temp_files"),
    ):
        await stem_separator.separate_audio(SONG, "minio://source-bucket/in.mp3")
    said = text_of(logged)
    assert SONG in said
    assert_hides(said, PRIVATE, str(tmp_path), "minio://", "vocal-bucket", "acc-bucket", "source-bucket")


@pytest.mark.asyncio
async def test_a_sent_event_logs_its_size_not_its_body(
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    client = AsyncMock(spec=RedpandaClient)
    producer = SeparationEventProducer(client=client, topic="events")
    event = SeparatedEvent(song_id=SONG, user_id="someone-private", status=SeparatedEventStatus.COMPLETE, request_id="req-1")
    assert await producer.send(event=event) is True
    said = text_of(logged)
    assert "events" in said
    assert_hides(said, "someone-private", "request_id", "{")


@pytest.mark.asyncio
async def test_an_emitted_message_is_logged_by_kind_and_topic_only(
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    producer = AsyncMock(spec=BaseProducer)
    handler = SeparationCommandHandler(
        producer=producer, consumer=AsyncMock(spec=BaseConsumer), vocal_bucket="vocals-b", accompaniment_bucket="accomp-b"
    )
    event = SeparatedEvent(song_id=SONG, user_id="someone-private", status=SeparatedEventStatus.COMPLETE, request_id="req-1")
    await handler._emit_message("events", event)
    said = text_of(logged)
    assert "SeparatedEvent" in said
    assert_hides(said, "someone-private", "request_id")


@pytest.mark.asyncio
async def test_a_message_that_is_not_a_command_is_not_dumped(
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    handler = SeparationCommandHandler(
        producer=AsyncMock(spec=BaseProducer),
        consumer=AsyncMock(spec=BaseConsumer),
        vocal_bucket="vocals-b",
        accompaniment_bucket="accomp-b",
    )
    message = message_with({"content": "not json {private-words"}, topic="audio-commands")
    await handler._process_single_message(message, set())
    said = text_of(logged)
    assert "audio-commands" in said
    assert_hides(said, "private-words")
    await asyncio.sleep(0)


def test_the_engine_logs_neither_the_model_directory_nor_the_audio_path(
    tmp_path: Path,
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    models = tmp_path / "model-cache-folder"
    audio = tmp_path / PRIVATE
    audio.write_bytes(b"x")
    engine = SeparationEngine(model_dir=str(models))
    separator = MagicMock()
    separator.separate.side_effect = RuntimeError("boom")
    with patch("separation_engine.Separator", return_value=separator), pytest.raises(SeparationError):
        engine.separate(str(audio), str(tmp_path / "out"))
    said = text_of(logged)
    assert "Loading separation model" in said
    assert "Separation failed" in said
    assert "RuntimeError" in said
    assert_hides(said, PRIVATE, "model-cache-folder", str(tmp_path))


def test_separation_error_text_holds_no_path_or_cause_text(tmp_path: Path) -> None:
    engine = SeparationEngine(model_dir=str(tmp_path))
    audio = tmp_path / PRIVATE
    with pytest.raises(FileNotFoundError) as missing:
        engine.separate(str(audio), str(tmp_path / "out"))
    assert PRIVATE not in str(missing.value)
    audio.write_bytes(b"x")
    separator = MagicMock()
    separator.separate.side_effect = RuntimeError(f"cannot read {audio}")
    with patch("separation_engine.Separator", return_value=separator), pytest.raises(SeparationError) as failed:
        engine.separate(str(audio), str(tmp_path / "out"))
    assert PRIVATE not in str(failed.value)
    assert "RuntimeError" in str(failed.value)


@pytest.mark.asyncio
async def test_stem_separation_error_text_holds_no_path(stem_separator: StemSeparator, tmp_path: Path) -> None:
    with (
        patch.object(stem_separator, "get_local_audio_path", side_effect=OSError(f"cannot open {tmp_path / PRIVATE}")),
        pytest.raises(StemSeparationError) as failed,
    ):
        await stem_separator.separate_audio(SONG, "minio://b/k.mp3")
    assert SONG in str(failed.value)
    assert PRIVATE not in str(failed.value)
    assert "OSError" in str(failed.value)
    with pytest.raises(FileNotFoundError) as missing:
        await stem_separator.get_local_audio_path(str(tmp_path / PRIVATE))
    assert PRIVATE not in str(missing.value)


def _info_and_up_hold_no_traceback(records: list[logging.LogRecord]) -> None:
    for record in records:
        if record.levelno >= logging.INFO:
            assert record.exc_info is None, f"{record.getMessage()!r} carries a traceback above debug level"


def test_a_failed_separation_logs_no_traceback_above_debug(
    tmp_path: Path,
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    audio = tmp_path / PRIVATE
    audio.write_bytes(b"x")
    separator = MagicMock()
    separator.separate.side_effect = RuntimeError(f"cannot read {audio}")
    with patch("separation_engine.Separator", return_value=separator), pytest.raises(SeparationError):
        SeparationEngine(model_dir=str(tmp_path)).separate(str(audio), str(tmp_path / "out"))
    _info_and_up_hold_no_traceback(logged)
    assert_hides(text_of(logged), PRIVATE)
    assert any(r.levelno == logging.DEBUG and r.exc_info for r in logged), "the traceback is still there at debug level"


@pytest.mark.asyncio
async def test_a_failed_stem_separation_logs_no_traceback_above_debug(
    stem_separator: StemSeparator,
    tmp_path: Path,
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    with (
        patch.object(stem_separator, "get_local_audio_path", side_effect=OSError(f"cannot open {tmp_path / PRIVATE}")),
        pytest.raises(StemSeparationError),
    ):
        await stem_separator.separate_audio(SONG, "minio://b/k.mp3")
    _info_and_up_hold_no_traceback(logged)
    said = text_of(logged)
    assert SONG in said
    assert "OSError" in said
    assert_hides(said, PRIVATE)
    assert any(r.levelno == logging.DEBUG and r.exc_info for r in logged)
