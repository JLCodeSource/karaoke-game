"""Characterisation tests for the stem separator, engine, service module and main that the other suites leave unpinned."""
# ruff: noqa: SLF001 - these pin private steps (bucket creation, model loading, the run loop) that have no other way in

import asyncio
import os
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from minio.error import MinioException

import main
import separation_service
from separation_command_handler import SeparationCommandHandler
from separation_engine import SeparationEngine, SeparationError
from separation_service import cleanup_separation_service, start_separation_service
from shared.utils.redpanda import message_with
from stem_separator import StemSeparator


@pytest.fixture
def cuda_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let a test set CUDA_VISIBLE_DEVICES and have it put back afterwards."""
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")


# --- StemSeparator ---


@pytest.mark.usefixtures("cuda_env")
def test_force_cpu_hides_the_gpu(vocal_bucket: str, accompaniment_bucket: str) -> None:
    separator = StemSeparator(vocal_bucket=vocal_bucket, accompaniment_bucket=accompaniment_bucket, force_cpu=True)
    assert separator.use_gpu is False
    assert os.environ["CUDA_VISIBLE_DEVICES"] == "-1"


def test_a_minio_failure_leaves_the_buckets_to_be_retried(vocal_bucket: str, accompaniment_bucket: str) -> None:
    with patch("shared.utils.minio.MinioClient.create_bucket_sync", side_effect=MinioException("down")):
        separator = StemSeparator(vocal_bucket=vocal_bucket, accompaniment_bucket=accompaniment_bucket)
    assert separator.buckets_ready is False
    separator._ensure_buckets_exist()  # the retry works once MinIO does
    assert separator.buckets_ready is True


def test_buckets_are_not_created_twice(vocal_bucket: str, accompaniment_bucket: str) -> None:
    separator = StemSeparator(vocal_bucket=vocal_bucket, accompaniment_bucket=accompaniment_bucket)
    with patch.object(separator.minio_client, "create_bucket_sync") as create:
        separator._ensure_buckets_exist()
    create.assert_not_called()


@pytest.mark.asyncio
async def test_perform_separation_reuses_an_existing_engine(
    tmp_path: Path, vocal_bucket: str, accompaniment_bucket: str
) -> None:
    vocals, accompaniment = tmp_path / "v.mp3", tmp_path / "a.mp3"
    vocals.write_bytes(b"v")
    accompaniment.write_bytes(b"a")
    engine = MagicMock()
    engine.separate.return_value = (str(vocals), str(accompaniment))
    separator = StemSeparator(vocal_bucket=vocal_bucket, accompaniment_bucket=accompaniment_bucket)
    separator.separator = engine
    out_vocals, out_accompaniment = await separator.perform_separation("song", "in.mp3", str(tmp_path), "fast")
    engine.separate.assert_called_once_with("in.mp3", str(tmp_path), "fast")
    assert await asyncio.to_thread(Path(out_vocals).read_bytes) == b"v"
    assert await asyncio.to_thread(Path(out_accompaniment).read_bytes) == b"a"
    await separator.cleanup_temp_files([out_vocals, out_accompaniment])


@pytest.mark.asyncio
async def test_cleanup_temp_files_logs_a_file_it_cannot_remove(
    tmp_path: Path, vocal_bucket: str, accompaniment_bucket: str
) -> None:
    stuck = tmp_path / "stuck.mp3"
    stuck.write_bytes(b"x")
    separator = StemSeparator(vocal_bucket=vocal_bucket, accompaniment_bucket=accompaniment_bucket)
    with patch("stem_separator.os.unlink", side_effect=OSError("busy")):
        await separator.cleanup_temp_files([str(stuck)])  # no raise
    assert stuck.exists()


# --- SeparationEngine ---


def test_a_model_without_an_instance_still_gets_the_output_directory(tmp_path: Path) -> None:
    separator = MagicMock()
    separator.model_instance = None
    audio = tmp_path / "in.mp3"
    audio.write_bytes(b"x")

    def make(*_args: object, **kwargs: object) -> MagicMock:
        separator.output_dir = kwargs["output_dir"]
        return separator

    def write_outputs(*_a: object, **_k: object) -> None:
        for name in ("vocals", "accompaniment"):
            (Path(str(separator.output_dir)) / f"{name}.mp3").write_bytes(b"x")

    separator.separate.side_effect = write_outputs
    with patch("separation_engine.Separator", side_effect=make), patch("separation_engine.gpu_processes", return_value=None):
        SeparationEngine(model_dir=str(tmp_path)).separate(str(audio), str(tmp_path / "out"))
    assert separator.output_dir == str(tmp_path / "out")


def test_missing_output_files_are_an_error(tmp_path: Path) -> None:
    separator = MagicMock()
    separator.model_instance = MagicMock()
    audio = tmp_path / "in.mp3"
    audio.write_bytes(b"x")
    with (
        patch("separation_engine.Separator", return_value=separator),
        patch("separation_engine.gpu_processes", return_value=None),
        pytest.raises(SeparationError, match="Expected output not found after separation"),
    ):
        SeparationEngine(model_dir=str(tmp_path)).separate(str(audio), str(tmp_path / "out"))


# --- separation_service module ---


@pytest.fixture
def service_handler() -> object:
    """A handler slot holding a stub, put back to what it was."""
    original = separation_service.handler
    stub = MagicMock()
    stub.producer.disconnect = AsyncMock()
    stub.consumer.disconnect = AsyncMock()
    separation_service.handler = stub
    yield stub
    separation_service.handler = original


@pytest.mark.asyncio
async def test_cleanup_disconnects_both_ends_and_forgets_the_handler(service_handler: MagicMock) -> None:
    await cleanup_separation_service()
    service_handler.producer.disconnect.assert_awaited_once()
    service_handler.consumer.disconnect.assert_awaited_once()
    assert separation_service.handler is None


@pytest.mark.asyncio
async def test_cleanup_finishes_even_when_a_disconnect_fails(service_handler: MagicMock) -> None:
    service_handler.producer.disconnect.side_effect = RuntimeError("stuck")
    await cleanup_separation_service()
    service_handler.consumer.disconnect.assert_not_called()  # the first failure ends the clean-up
    assert separation_service.handler is None


@pytest.mark.asyncio
async def test_cleanup_without_a_handler_is_a_no_op() -> None:
    separation_service.handler = None
    await cleanup_separation_service()
    assert separation_service.handler is None


@pytest.mark.usefixtures("cuda_env")
def test_the_shared_engine_is_built_in_cpu_mode_when_forced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORCE_CPU_MODE", "true")
    separation_service._get_separator.cache_clear()
    try:
        with patch("separation_service.SeparationEngine") as engine:
            assert separation_service._get_separator() is engine.return_value
        assert os.environ["CUDA_VISIBLE_DEVICES"] == "-1"
    finally:
        separation_service._get_separator.cache_clear()


@pytest.mark.asyncio
async def test_start_runs_the_consume_loop_of_the_handler_it_made() -> None:
    made = MagicMock(spec=SeparationCommandHandler)
    made.consume_and_process_commands = AsyncMock()

    async def initialise() -> SeparationCommandHandler:
        separation_service.handler = made
        return made

    original = separation_service.handler
    try:
        with patch("separation_service.initialize_separation_service", initialise):
            await start_separation_service()
    finally:
        separation_service.handler = original
    made.consume_and_process_commands.assert_awaited_once()


@pytest.mark.asyncio
async def test_start_does_not_loop_when_no_handler_was_made() -> None:
    original = separation_service.handler
    separation_service.handler = None
    try:
        with patch("separation_service.initialize_separation_service", AsyncMock()):
            await start_separation_service()
    finally:
        separation_service.handler = original


@pytest.mark.asyncio
async def test_separate_vocals_wraps_an_unexpected_failure(tmp_path: Path) -> None:
    audio = tmp_path / "in.wav"
    audio.write_bytes(b"x")
    engine = MagicMock()
    engine.separate.side_effect = RuntimeError("model blew up")
    with (
        patch("separation_service._get_separator", return_value=engine),
        pytest.warns(DeprecationWarning, match="separate_vocals is deprecated"),
        pytest.raises(SeparationError, match="Failed to separate audio: model blew up"),
    ):
        await separation_service.separate_vocals(str(audio), str(tmp_path / "v.mp3"), str(tmp_path / "a.mp3"))


@pytest.mark.asyncio
@pytest.mark.parametrize("existing", ["vocals", "accompaniment"])
async def test_separate_vocals_refuses_to_overwrite_an_output(tmp_path: Path, existing: str) -> None:
    audio = tmp_path / "in.wav"
    audio.write_bytes(b"x")
    vocals, accompaniment = tmp_path / "v.mp3", tmp_path / "a.mp3"
    (vocals if existing == "vocals" else accompaniment).write_bytes(b"old")
    with (
        pytest.warns(DeprecationWarning, match="separate_vocals is deprecated"),
        pytest.raises(FileExistsError, match="already exists"),
    ):
        await separation_service.separate_vocals(str(audio), str(vocals), str(accompaniment))


# --- main ---


@pytest.mark.asyncio
async def test_cancelling_the_run_loop_is_not_retried() -> None:
    start = AsyncMock(side_effect=asyncio.CancelledError)
    cleanup = AsyncMock()
    with (
        patch("main.separation_service.start_separation_service", start),
        patch("main.separation_service.cleanup_separation_service", cleanup),
        pytest.raises(asyncio.CancelledError),
    ):
        await main._run_commands()
    cleanup.assert_not_called()


@pytest.mark.asyncio
async def test_polling_commands_keeps_the_valid_ones() -> None:
    from separation_command_consumer import SeparationCommandConsumer

    client = MagicMock()
    client.poll_messages = AsyncMock(
        return_value=[
            message_with(
                {"content": '{"song_id": "s", "command": "split", "request_id": "r", "version": "1.0"}'},
            ),
            message_with({"content": "nope"}),
        ]
    )
    commands = await SeparationCommandConsumer(client=client, topic="t").poll_commands()
    assert [c.song_id for c in commands] == ["s"]


@pytest.mark.asyncio
async def test_a_loop_that_returns_is_started_again_with_the_first_delay() -> None:
    start = AsyncMock(side_effect=[None, asyncio.CancelledError])
    with patch("main.separation_service.start_separation_service", start), pytest.raises(asyncio.CancelledError):
        await main._run_commands()
    assert start.await_count == 2


@pytest.mark.asyncio
async def test_separate_vocals_passes_a_missing_file_error_through(tmp_path: Path) -> None:
    audio = tmp_path / "in.wav"
    audio.write_bytes(b"x")
    engine = MagicMock()
    engine.separate.side_effect = FileNotFoundError("model file gone")
    with (
        patch("separation_service._get_separator", return_value=engine),
        pytest.warns(DeprecationWarning, match="separate_vocals is deprecated"),
        pytest.raises(FileNotFoundError, match="model file gone"),
    ):
        await separation_service.separate_vocals(str(audio), str(tmp_path / "v.mp3"), str(tmp_path / "a.mp3"))


@pytest.mark.asyncio
async def test_cleanup_skips_ends_that_cannot_disconnect() -> None:
    original = separation_service.handler
    separation_service.handler = MagicMock(producer=object(), consumer=None)
    try:
        await cleanup_separation_service()
        assert separation_service.handler is None
    finally:
        separation_service.handler = original
