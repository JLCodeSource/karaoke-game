"""Later options: a song's other separation options, run when time allows after the first one made it playable.

A SPLIT command with ``params["later"]`` is one of them. Its events say which option they are about and that it is a
later run, so the game records them per option and leaves the song's own status alone. A later run makes no notes:
the notes come from the active option's vocals, which the first run made.
"""

import asyncio
from collections.abc import Awaitable, Callable
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from separation_command_handler import SeparationCommandHandler
from shared.interfaces.base_consumer import BaseConsumer
from shared.interfaces.base_producer import BaseProducer
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.schemas.separated_event import SeparatedEvent

VOCALS, BACKING, SOURCE = "vocals-bucket", "backing-bucket", "source-bucket"


def _handler(
    producer: AsyncMock,
    *,
    stems_exist: bool = False,
    separate: Callable[[str, str, str], Awaitable[dict[str, str]]] | None = None,
    max_concurrent: int = 5,
) -> SeparationCommandHandler:
    with patch("separation_command_handler.StemSeparator") as separator_class:
        separator = MagicMock()
        separator.vocal_bucket, separator.accompaniment_bucket = VOCALS, BACKING
        separator.minio_client.object_exists = AsyncMock(return_value=stems_exist)
        separator.separate_audio = separate or AsyncMock(return_value={})
        separator_class.return_value = separator
        return SeparationCommandHandler(
            producer=producer,
            consumer=AsyncMock(spec=BaseConsumer),
            vocal_bucket=VOCALS,
            accompaniment_bucket=BACKING,
            source_bucket=SOURCE,
            max_concurrent=max_concurrent,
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


class _GatedSeparator:
    """separate_audio that records which option started and holds each run until the test lets it finish."""

    def __init__(self) -> None:
        self.started: list[str] = []
        self.release: dict[str, asyncio.Event] = {}

    async def separate_audio(self, _song_id: str, _audio_path: str, option: str) -> dict[str, str]:
        self.started.append(option)
        await self.release.setdefault(option, asyncio.Event()).wait()
        return {}

    def finish(self, option: str) -> None:
        self.release.setdefault(option, asyncio.Event()).set()


async def _settle() -> None:
    for _ in range(20):
        await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_a_first_run_goes_before_later_runs_queued_ahead_of_it() -> None:
    gated = _GatedSeparator()
    handler = _handler(AsyncMock(spec=BaseProducer), separate=gated.separate_audio)
    running = asyncio.create_task(handler.handle(_split("high", later=True)))
    await _settle()
    waiting = [asyncio.create_task(handler.handle(_split(option, later=True))) for option in ("melband", "bsr368")]
    first = asyncio.create_task(handler.handle(_split("fast", later=False)))
    await _settle()
    assert gated.started == ["high"], "one run at a time"

    gated.finish("high")
    await _settle()
    assert gated.started == ["high", "fast"], "the waiting first run goes before the later runs queued ahead of it"

    for option in ("fast", "melband", "bsr368"):
        gated.finish(option)
    await asyncio.gather(running, first, *waiting)
    assert gated.started == ["high", "fast", "melband", "bsr368"], "later runs in the order they came"


@pytest.mark.asyncio
async def test_waiting_later_runs_never_take_the_slots_a_first_run_needs() -> None:
    gated = _GatedSeparator()
    # one slot: a later run waiting in it would shut out the first run
    handler = _handler(AsyncMock(spec=BaseProducer), separate=gated.separate_audio, max_concurrent=1)
    later = [asyncio.create_task(handler.handle(_split(option, later=True))) for option in ("high", "melband")]
    await _settle()
    first = asyncio.create_task(handler.handle(_split("fast", later=False)))
    gated.finish("high")
    await _settle()
    assert gated.started == ["high", "fast"]

    gated.finish("fast")
    gated.finish("melband")
    await asyncio.gather(first, *later)


@pytest.mark.asyncio
@pytest.mark.parametrize("stems_exist", [False, True])
async def test_a_split_that_brings_its_own_notes_makes_none(*, stems_exist: bool) -> None:
    producer = AsyncMock(spec=BaseProducer)
    command = AudioProcessingCommand(
        song_id="song-1",
        command=AudioProcessingCommandType.SPLIT,
        params={"quality": "fast", "skip_melody": True},
        request_id="req-song-1",
    )
    await _handler(producer, stems_exist=stems_exist).handle(command)

    events = [sent for sent in _sent(producer) if isinstance(sent, SeparatedEvent)]
    assert [event.status.value for event in events] == ["pending", "processing", "complete"]
    assert [sent for sent in _sent(producer) if isinstance(sent, AudioProcessingCommand)] == []
