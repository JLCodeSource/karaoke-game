"""The notes service logs ids, counts and kinds: never a file path, a bucket key, a user id or a whole result."""
# ruff: noqa: SLF001 - the handler's private steps are where the log lines are

import logging
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from test_malformed_audio import FakeMinio, extractor_for

from notes_command_handler import NotesCommandHandler
from notes_event_producer import NotesEventProducer
from shared.interfaces.base_consumer import BaseConsumer
from shared.interfaces.base_producer import BaseProducer
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.schemas.melody_event import MelodyEvent, MelodyEventStatus
from shared.testing.logs import logged, text_of  # noqa: F401 - logged is a fixture, found by name
from shared.utils.redpanda import RedpandaClient
from shared.utils.synth_clip import write_wav


def assert_hides(said: str, *hidden: str) -> None:
    for text in hidden:
        assert text not in said, f"the log says {text!r}"


@pytest.mark.asyncio
async def test_extracting_a_melody_logs_a_note_count_not_paths_or_keys(
    tmp_path: Path,
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    minio = FakeMinio(write_wav(tmp_path / "clip.wav").read_bytes())
    result = await extractor_for(minio).extract_melody("tune-one", "minio://private-vocals/tune-one_vocals.mp3")
    said = text_of(logged)
    assert str(len(result["melody"])) in said
    assert_hides(said, "private-vocals", "minio://", "tune-one_vocals.mp3", "tune-one.json", "tune-one.mid", str(tmp_path))


@pytest.mark.asyncio
async def test_the_standalone_extractor_logs_no_paths(
    tmp_path: Path,
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    from melody import extract_melody

    vocals = write_wav(tmp_path / "private-folder-name.wav")
    await extract_melody(str(vocals), str(tmp_path / "out-folder-name.json"))
    assert_hides(text_of(logged), "private-folder-name", "out-folder-name", str(tmp_path))


@pytest.mark.asyncio
async def test_a_sent_event_logs_kind_and_ids_not_keys_or_errors(
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    producer = NotesEventProducer(client=AsyncMock(spec=RedpandaClient), topic="melody-events")
    event = MelodyEvent(
        song_id="tune-one",
        user_id="someone-private",
        status=MelodyEventStatus.COMPLETE,
        request_id="req-1",
        midi_minio_key="minio://private-bucket/tune-one.mid",
        json_minio_key="minio://private-bucket/tune-one.json",
        error="could not read /home/someone/private.mp3",
    )
    assert await producer.send(event=event) is True
    said = text_of(logged)
    assert "melody-events" in said
    assert "tune-one" in said
    assert_hides(said, "someone-private", "private-bucket", "minio://", "/home/someone", "melody_event")


def _handler() -> NotesCommandHandler:
    with patch("notes_command_handler.MelodyExtractor"):
        return NotesCommandHandler(
            producer=AsyncMock(spec=BaseProducer), consumer=AsyncMock(spec=BaseConsumer), melody_bucket="melody-b"
        )


@pytest.mark.asyncio
async def test_a_finished_command_logs_a_note_count_not_the_result(
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    handler = _handler()
    notes = [{"start": 1.25, "duration": 0.5, "midi": 61}] * 3
    handler.extractor.extract_melody = AsyncMock(  # type: ignore[method-assign]
        return_value={"midi_file": "minio://melody-b/t.mid", "json_file": "minio://melody-b/t.json", "melody": notes}
    )
    with patch.object(handler, "_check_melody_files_exist", return_value=False):
        command = AudioProcessingCommand(
            song_id="tune-one",
            user_id="someone-private",
            command=AudioProcessingCommandType.EXTRACT_MELODY,
            request_id="req-1",
            params={"audio_path": "minio://private-vocals/tune-one_vocals.mp3"},
        )
        await handler.handle(command)
    said = text_of(logged)
    assert "tune-one" in said
    assert_hides(said, "private-vocals", "minio://", "1.25", "someone-private", "melody-b/t")


@pytest.mark.asyncio
async def test_an_emitted_message_is_logged_by_kind_and_topic_only(
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    handler = _handler()
    event = MelodyEvent(song_id="tune-one", user_id="someone-private", status=MelodyEventStatus.PROCESSING, request_id="req-1")
    await handler._emit_message("melody-events", event)
    said = text_of(logged)
    assert "MelodyEvent" in said
    assert_hides(said, "someone-private", "request_id")
