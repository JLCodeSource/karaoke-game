"""Characterisation tests for the command handler's consume loop, task clean-up and error paths."""
# ruff: noqa: SLF001 - these pin the handler's private loop steps, which have no public way in

import asyncio
import json
from typing import cast
from unittest.mock import AsyncMock, patch

import pytest

from separation_command_handler import SeparationCommandHandler
from shared.interfaces.base_consumer import BaseConsumer
from shared.interfaces.base_producer import BaseProducer
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.schemas.separated_event import SeparatedEvent, SeparatedEventStatus
from shared.utils.redpanda import message_with


class _Absent:
    """A producer or consumer slot that is configured but falsy, as the handler's guards expect."""

    def __bool__(self) -> bool:
        return False


def _command(request_id: str = "req") -> AudioProcessingCommand:
    return AudioProcessingCommand(
        song_id="song", user_id="user", command=AudioProcessingCommandType.SPLIT, request_id=request_id, version="1.0"
    )


@pytest.fixture
def producer() -> AsyncMock:
    return AsyncMock(spec=BaseProducer)


@pytest.fixture
def consumer() -> AsyncMock:
    return AsyncMock(spec=BaseConsumer)


@pytest.fixture
def handler(
    producer: AsyncMock, consumer: AsyncMock, vocal_bucket: str, accompaniment_bucket: str
) -> SeparationCommandHandler:
    return SeparationCommandHandler(
        producer=producer, consumer=consumer, vocal_bucket=vocal_bucket, accompaniment_bucket=accompaniment_bucket
    )


@pytest.mark.asyncio
async def test_emit_without_a_producer_sends_nothing(
    consumer: AsyncMock, vocal_bucket: str, accompaniment_bucket: str
) -> None:
    handler = SeparationCommandHandler(
        producer=cast("BaseProducer[SeparatedEvent | AudioProcessingCommand]", _Absent()),
        consumer=consumer,
        vocal_bucket=vocal_bucket,
        accompaniment_bucket=accompaniment_bucket,
    )
    event = SeparatedEvent(song_id="song", user_id="user", status=SeparatedEventStatus.PENDING, request_id="req")
    await handler._emit_message("topic", event)  # returns quietly: no producer to call


@pytest.mark.asyncio
async def test_consuming_without_a_consumer_returns_at_once(
    producer: AsyncMock, vocal_bucket: str, accompaniment_bucket: str
) -> None:
    handler = SeparationCommandHandler(
        producer=producer,
        consumer=cast("BaseConsumer", _Absent()),
        vocal_bucket=vocal_bucket,
        accompaniment_bucket=accompaniment_bucket,
    )
    await handler.consume_and_process_commands()
    producer.send.assert_not_called()


@pytest.mark.asyncio
async def test_a_failing_poll_is_logged_and_retried_after_a_second(
    handler: SeparationCommandHandler, consumer: AsyncMock
) -> None:
    consumer.poll_messages.side_effect = RuntimeError("broker gone")
    sleep = AsyncMock()
    with patch("separation_command_handler.asyncio.sleep", sleep):
        await handler._consume_and_process_batch(set())
    sleep.assert_awaited_once_with(1)
    consumer.commit_offsets.assert_not_called()


@pytest.mark.asyncio
async def test_a_valid_message_becomes_a_tracked_background_task(handler: SeparationCommandHandler) -> None:
    command = _command()
    message = message_with({"content": json.dumps(command.model_dump(mode="json"))})
    background: set[asyncio.Task[None]] = set()
    with patch.object(handler, "handle", AsyncMock()) as handle:
        await handler._process_single_message(message, background)
        assert len(background) == 1
        await asyncio.gather(*background)
        await asyncio.sleep(0)  # let the done callback drop the finished task
    handle.assert_awaited_once()
    assert handle.await_args is not None
    assert handle.await_args.args[0].request_id == "req"
    assert background == set()


@pytest.mark.asyncio
async def test_an_unparseable_message_starts_no_task(handler: SeparationCommandHandler) -> None:
    background: set[asyncio.Task[None]] = set()
    await handler._process_single_message(message_with({"content": "not json {"}), background)
    assert background == set()


@pytest.mark.asyncio
async def test_an_error_while_handling_a_message_is_swallowed(handler: SeparationCommandHandler) -> None:
    background: set[asyncio.Task[None]] = set()
    message = message_with({"content": json.dumps(_command().model_dump(mode="json"))})
    with patch("separation_command_handler.asyncio.create_task", side_effect=RuntimeError("no loop")):
        await handler._process_single_message(message, background)
    assert background == set()


@pytest.mark.asyncio
async def test_cleanup_with_no_tasks_does_nothing(handler: SeparationCommandHandler) -> None:
    await handler._cleanup_background_tasks(set())


@pytest.mark.asyncio
async def test_cleanup_cancels_running_tasks_and_skips_finished_ones(handler: SeparationCommandHandler) -> None:
    running = asyncio.create_task(asyncio.sleep(60))
    finished = asyncio.create_task(asyncio.sleep(0))
    await finished
    await handler._cleanup_background_tasks({running, finished})
    assert running.cancelled()
    assert not finished.cancelled()


@pytest.mark.asyncio
async def test_cleanup_gives_up_after_the_timeout(handler: SeparationCommandHandler) -> None:
    task = asyncio.create_task(asyncio.sleep(60))

    wait_for = AsyncMock(side_effect=TimeoutError)
    with patch("separation_command_handler.asyncio.wait_for", wait_for):
        await handler._cleanup_background_tasks({task})  # logs the timeout and returns
    assert wait_for.await_args is not None
    assert wait_for.await_args.kwargs["timeout"] == 5.0
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_cancelling_the_consume_loop_cleans_up_and_reraises(
    handler: SeparationCommandHandler, consumer: AsyncMock
) -> None:
    consumer.poll_messages.return_value = []
    loop_task = asyncio.create_task(handler.consume_and_process_commands())
    await asyncio.sleep(0.05)
    loop_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await loop_task
    consumer.subscribe.assert_awaited_once_with([handler.command_topic])


@pytest.mark.asyncio
async def test_an_unknown_stem_type_is_reported_as_missing(handler: SeparationCommandHandler) -> None:
    assert await handler.check_separated_file_exists("song", "drums") is False


@pytest.mark.asyncio
async def test_an_error_inside_process_command_is_logged_not_raised(
    handler: SeparationCommandHandler, producer: AsyncMock
) -> None:
    with patch.object(handler, "handle_split", AsyncMock(side_effect=RuntimeError("boom"))):
        await handler.process_command(_command())
    statuses = [call.args[1].status.value for call in producer.send.await_args_list]
    assert statuses == ["processing"]  # no error event: handle_split reports its own failures


@pytest.mark.asyncio
async def test_a_batch_processes_every_message_then_commits(handler: SeparationCommandHandler, consumer: AsyncMock) -> None:
    messages = [message_with({"content": "junk"}), message_with({"content": "more junk"})]
    consumer.poll_messages.return_value = messages
    with (
        patch.object(handler, "_process_single_message", AsyncMock()) as process,
        patch("separation_command_handler.asyncio.sleep", AsyncMock()),
    ):
        await handler._consume_and_process_batch(set())
    assert process.await_count == 2
    consumer.commit_offsets.assert_awaited_once()
