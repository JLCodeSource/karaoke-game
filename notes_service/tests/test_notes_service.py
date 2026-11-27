"""
Unit tests for notes_service functions.

Tests cover service initialization and main functions using real components
where possible, with minimal mocking of external dependencies only.
"""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

import notes_service
from shared.utils.minio import MinioClient


class TestNotesService:
    """Test cases for notes_service functions."""

    @pytest.mark.asyncio
    async def test_service_imports_and_basic_structure(self) -> None:
        """Test that service modules can be imported and have expected structure."""
        # Test that we can import the main service functions
        from notes_service import initialize_notes_service, start_notes_service

        # Verify functions exist
        assert callable(initialize_notes_service)
        assert callable(start_notes_service)

    @pytest.mark.asyncio
    async def test_service_initialization_succeeds_with_redpanda(self) -> None:
        """Test that service initialization succeeds when Redpanda is available."""
        from notes_service import initialize_notes_service

        # This should succeed if Redpanda is available
        handler = await initialize_notes_service()

        # Verify we got a handler back
        assert handler is not None
        assert hasattr(handler, "consume_and_process_commands")


@pytest.fixture
def real_service_env(
    monkeypatch: pytest.MonkeyPatch, melody_bucket: str, vocal_bucket: str, event_topic: str, command_topic: str
) -> None:
    """Point the service's own configuration at this test's buckets and topics, and start with no handler."""
    monkeypatch.setenv("MELODY_BUCKET", melody_bucket)
    monkeypatch.setenv("VOCAL_BUCKET", vocal_bucket)
    monkeypatch.setenv("MELODY_EVENT_TOPIC", event_topic)
    monkeypatch.setenv("AUDIO_COMMAND_TOPIC", command_topic)
    monkeypatch.setattr(notes_service, "handler", None)


@pytest.mark.usefixtures("real_service_env")
class TestNotesServiceOnRealServers:
    """notes_service's entry points against the real MinIO and Redpanda."""

    @pytest.mark.asyncio
    async def test_initialize_reads_the_environment(
        self, melody_bucket: str, vocal_bucket: str, event_topic: str, command_topic: str
    ) -> None:
        handler = await notes_service.initialize_notes_service()

        assert notes_service.handler is handler
        assert (handler.melody_bucket, handler.vocal_bucket) == (melody_bucket, vocal_bucket)
        assert (handler.event_topic, handler.command_topic) == (event_topic, command_topic)
        assert handler.max_concurrent == 3

    @pytest.mark.asyncio
    async def test_start_initialises_the_handler_when_there_is_none_and_listens_until_cancelled(self) -> None:
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(notes_service.start_notes_service(), timeout=3)

        assert notes_service.handler is not None

    @pytest.mark.asyncio
    async def test_start_uses_the_handler_it_already_has(self, monkeypatch: pytest.MonkeyPatch) -> None:
        handler = await notes_service.initialize_notes_service()
        consume = AsyncMock()
        monkeypatch.setattr(handler, "consume_and_process_commands", consume)
        monkeypatch.setattr(notes_service, "initialize_notes_service", AsyncMock(side_effect=AssertionError))

        await notes_service.start_notes_service()

        consume.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_start_returns_quietly_when_interrupted_from_the_keyboard(self, monkeypatch: pytest.MonkeyPatch) -> None:
        handler = await notes_service.initialize_notes_service()
        monkeypatch.setattr(handler, "consume_and_process_commands", AsyncMock(side_effect=KeyboardInterrupt))

        await notes_service.start_notes_service()

    @pytest.mark.asyncio
    async def test_start_logs_and_reraises_an_error_from_the_loop(self, monkeypatch: pytest.MonkeyPatch) -> None:
        handler = await notes_service.initialize_notes_service()
        monkeypatch.setattr(handler, "consume_and_process_commands", AsyncMock(side_effect=RuntimeError("loop broke")))

        with pytest.raises(RuntimeError, match="loop broke"):
            await notes_service.start_notes_service()

    @pytest.mark.asyncio
    async def test_start_fails_when_initialisation_leaves_no_handler(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(notes_service, "initialize_notes_service", AsyncMock(return_value=None))

        with pytest.raises(RuntimeError, match="initialization failed"):
            await notes_service.start_notes_service()

    @pytest.mark.asyncio
    async def test_standalone_extraction_writes_the_midi_and_json_files(
        self, minio_client: MinioClient, vocal_bucket: str, melody_bucket: str, open_strings_wav: Path
    ) -> None:
        await minio_client.upload_file(vocal_bucket, "solo.wav", str(open_strings_wav))

        result = await notes_service.extract_melody_standalone("solo", f"minio://{vocal_bucket}/solo.wav")

        assert result["midi_file"] == f"minio://{melody_bucket}/solo.mid"
        assert result["json_file"] == f"minio://{melody_bucket}/solo.json"
        assert sorted(str(name) for name in await minio_client.list_objects(melody_bucket)) == ["solo.json", "solo.mid"]

    @pytest.mark.asyncio
    async def test_the_deprecated_extract_melody_runs_the_extractor_but_returns_an_empty_list(
        self, minio_client: MinioClient, vocal_bucket: str, melody_bucket: str, open_strings_wav: Path
    ) -> None:
        """Its third argument is taken as the output bucket (not a JSON path), and the notes are never returned."""
        await minio_client.upload_file(vocal_bucket, "legacy.wav", str(open_strings_wav))

        notes = await notes_service.extract_melody("legacy", f"minio://{vocal_bucket}/legacy.wav", melody_bucket)

        assert notes == []
        assert sorted(str(name) for name in await minio_client.list_objects(melody_bucket)) == ["legacy.json", "legacy.mid"]
