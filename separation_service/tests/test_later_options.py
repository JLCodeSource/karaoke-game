"""Later options: a song's other separation options, run when time allows after the first one made it playable.

A SPLIT command with ``params["later"]`` is one of them. Its events say which option they are about and that it is a
later run, so the game records them per option and leaves the song's own status alone. A later run makes no notes:
the notes come from the active option's vocals, which the first run made.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from separation_command_handler import SeparationCommandHandler
from shared.interfaces.base_consumer import BaseConsumer
from shared.interfaces.base_producer import BaseProducer
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.schemas.separated_event import SeparatedEvent

VOCALS, BACKING, SOURCE = "vocals-bucket", "backing-bucket", "source-bucket"


def _handler(producer: AsyncMock, *, stems_exist: bool = False) -> SeparationCommandHandler:
    with patch("separation_command_handler.StemSeparator") as separator_class:
        separator = MagicMock()
        separator.vocal_bucket, separator.accompaniment_bucket = VOCALS, BACKING
        separator.minio_client.object_exists = AsyncMock(return_value=stems_exist)
        separator.separate_audio = AsyncMock(return_value={})
        separator_class.return_value = separator
        return SeparationCommandHandler(
            producer=producer,
            consumer=AsyncMock(spec=BaseConsumer),
            vocal_bucket=VOCALS,
            accompaniment_bucket=BACKING,
            source_bucket=SOURCE,
        )


def _split(option: str, *, later: bool) -> AudioProcessingCommand:
    params: dict[str, str | float | int | bool] = {"quality": option}
    if later:
        params["later"] = True
    return AudioProcessingCommand(
        song_id="song-1", command=AudioProcessingCommandType.SPLIT, params=params, request_id="req-song-1"
    )


def _sent(producer: AsyncMock) -> list[object]:
    return [call.args[1] for call in producer.send.call_args_list]


@pytest.mark.asyncio
@pytest.mark.parametrize("later", [False, True])
async def test_every_event_names_the_option_and_whether_it_is_a_later_run(*, later: bool) -> None:
    producer = AsyncMock(spec=BaseProducer)
    await _handler(producer).handle(_split("melband", later=later))

    events = [sent for sent in _sent(producer) if isinstance(sent, SeparatedEvent)]
    assert [event.status.value for event in events] == ["pending", "processing", "complete"]
    assert {(event.model_dump().get("option"), event.model_dump().get("later")) for event in events} == {("melband", later)}


@pytest.mark.asyncio
@pytest.mark.parametrize("stems_exist", [False, True])
async def test_a_later_run_makes_no_notes(*, stems_exist: bool) -> None:
    producer = AsyncMock(spec=BaseProducer)
    await _handler(producer, stems_exist=stems_exist).handle(_split("bsr368", later=True))

    assert [sent for sent in _sent(producer) if isinstance(sent, AudioProcessingCommand)] == []


@pytest.mark.asyncio
async def test_the_first_run_still_makes_the_notes() -> None:
    producer = AsyncMock(spec=BaseProducer)
    await _handler(producer).handle(_split("fast", later=False))

    [melody] = [sent for sent in _sent(producer) if isinstance(sent, AudioProcessingCommand)]
    assert melody.command == AudioProcessingCommandType.EXTRACT_MELODY
