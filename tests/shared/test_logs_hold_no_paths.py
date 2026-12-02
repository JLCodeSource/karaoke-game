"""The shared helpers log ids, sizes and kinds, never a file path, an object key or a whole message."""

import asyncio
import logging
from pathlib import Path

import pytest

from shared.testing.logs import logged, text_of  # noqa: F401 - logged is a fixture, found by name
from shared.utils.minio import MinioClient
from shared.utils.redpanda import Message, command_from_message

STEM = "tune-one_vocals.mp3"


@pytest.mark.asyncio
async def test_a_download_logs_its_size_not_its_path_or_key(
    minio_storage: MinioClient,
    tmp_path: Path,
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    bucket = f"logs-{tmp_path.name[-8:].lower().replace('_', '-')}"
    source = tmp_path / "source.bin"
    source.write_bytes(b"x" * 1234)
    await minio_storage.upload_file(bucket, STEM, str(source))
    target = tmp_path / "private-folder-name" / "downloaded.bin"
    target.parent.mkdir()
    await asyncio.wait_for(minio_storage.download_file(bucket, STEM, str(target)), timeout=30)
    said = text_of(logged)
    assert "1234" in said, "the size is what an operator needs"
    for hidden in (str(tmp_path), "private-folder-name", STEM):
        assert hidden not in said


def test_an_invalid_command_logs_how_many_fields_are_wrong_not_what_was_sent(
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    message: Message = {
        "topic": "audio-commands",
        "partition": 0,
        "offset": 1,
        "key": None,
        "timestamp": 0,
        "schema_id": None,
        "value": {"content": {"command": "/home/someone/private/song.mp3", "song_id": "a"}},
    }
    assert command_from_message(message) is None
    said = text_of(logged)
    assert "audio-commands" in said
    assert "invalid" in said.lower()
    assert "/home/someone" not in said
    assert "private" not in said
