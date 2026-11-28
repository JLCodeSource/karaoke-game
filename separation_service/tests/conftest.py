"""
Pytest configuration and shared fixtures for separation service tests.
"""

import asyncio
import tempfile
import uuid
import wave
from collections.abc import AsyncGenerator, Generator
from pathlib import Path

import pytest
import pytest_asyncio
import torch

from separation_command_consumer import SeparationCommandConsumer
from separation_command_handler import SeparationCommandHandler
from separation_event_producer import SeparationEventProducer
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.utils.minio import MinioClient
from shared.utils.redpanda import RedpandaClient, RedpandaClientError
from stem_separator import StemSeparator

# Real MinIO and Redpanda for the whole run (shared/testing/servers.py): started once, or the TEST_* servers when set.
pytest_plugins = ("shared.testing.servers",)


@pytest.fixture(scope="session", autouse=True)
def _real_servers(service_env: None) -> None:
    """Every test here runs with MINIO_* and REDPANDA_BROKERS pointing at the test servers."""


@pytest.fixture
def gpu_name() -> str:
    """The name the faked GPU reports."""
    return "Fake RTX 9000"


@pytest.fixture
def cuda_present(monkeypatch: pytest.MonkeyPatch, gpu_name: str) -> None:
    """torch.cuda reports a GPU, whatever hardware the test runs on."""
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(torch.cuda, "get_device_name", lambda _index=0: gpu_name)


@pytest.fixture
def cuda_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    """torch.cuda reports no GPU, whatever hardware the test runs on."""
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)


@pytest.fixture
def event_loop() -> Generator[asyncio.AbstractEventLoop, None, None]:
    """Create an instance of the default event loop for the test session."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture
def temp_dir() -> Generator[Path, None, None]:
    """Create a temporary directory for tests."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        yield Path(tmp_dir)


@pytest.fixture
def temp_audio_file(temp_dir: Path) -> Path:
    """Create a temporary WAV file for testing."""
    audio_file = temp_dir / f"test-{uuid.uuid4().hex[:8]}.wav"
    with wave.open(str(audio_file), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"\x00" * 44100)  # 1 second of silence
    return audio_file


@pytest.fixture
def temp_mp3_file(temp_dir: Path) -> Path:
    """Create a temporary MP3 file for testing."""
    mp3_file = temp_dir / f"test-{uuid.uuid4().hex[:8]}.mp3"
    # Create a dummy MP3 file
    mp3_file.write_bytes(b"ID3\x03\x00\x00\x00\x00\x00\x00")  # Minimal MP3 header
    return mp3_file


@pytest_asyncio.fixture
async def redpanda_client() -> AsyncGenerator[RedpandaClient, None]:
    """Create a real Redpanda client for testing."""
    client = RedpandaClient(client_id=f"test-client-{uuid.uuid4().hex[:12]}")
    try:
        await client.connect()
        yield client
    finally:
        if await client.is_connected():
            await client.disconnect()


@pytest.fixture
def minio_client() -> MinioClient:
    """Create a real MinIO client for testing."""
    return MinioClient()


@pytest_asyncio.fixture
async def test_topic(redpanda_client: RedpandaClient) -> AsyncGenerator[str, None]:
    """Create a unique test topic and clean it up after the test."""
    topic_name = f"test-topic-{uuid.uuid4().hex[:12]}"
    try:
        # Ensure we're connected before creating topic
        if not await redpanda_client.is_connected():
            await redpanda_client.connect()
        await redpanda_client.create_topic(topic_name, partitions=1, replication_factor=1)
        yield topic_name
    finally:
        if not await redpanda_client.is_connected():
            await redpanda_client.connect()
        await redpanda_client.delete_topic(topic_name)
        await redpanda_client.disconnect()


@pytest_asyncio.fixture
async def test_bucket(minio_client: MinioClient) -> AsyncGenerator[str, None]:
    """Create a unique test bucket and clean it up after the test."""
    bucket_name = f"test-bucket-{uuid.uuid4().hex[:12]}"
    try:
        await minio_client.create_bucket(bucket_name)
        yield bucket_name
    finally:
        # Clean up all objects in the bucket first
        objects = await minio_client.list_objects(bucket_name)
        for obj in objects:
            if obj:
                await minio_client.delete_object(bucket_name, obj)
        await minio_client.delete_bucket(bucket_name)


@pytest_asyncio.fixture
async def vocal_bucket(minio_client: MinioClient) -> AsyncGenerator[str, None]:
    """Create a test vocal bucket."""
    bucket_name = f"test-vocals-{uuid.uuid4().hex[:12]}"
    try:
        await minio_client.create_bucket(bucket_name)
        yield bucket_name
    finally:
        objects = await minio_client.list_objects(bucket_name)
        for obj in objects:
            if obj:
                await minio_client.delete_object(bucket_name, obj)
        await minio_client.delete_bucket(bucket_name)


@pytest_asyncio.fixture
async def accompaniment_bucket(minio_client: MinioClient) -> AsyncGenerator[str, None]:
    """Create a test accompaniment bucket."""
    bucket_name = f"test-accompaniment-{uuid.uuid4().hex[:12]}"
    try:
        await minio_client.create_bucket(bucket_name)
        yield bucket_name
    finally:
        objects = await minio_client.list_objects(bucket_name)
        for obj in objects:
            if obj:
                await minio_client.delete_object(bucket_name, obj)
        await minio_client.delete_bucket(bucket_name)


@pytest.fixture
def sample_command() -> AudioProcessingCommand:
    """Create a sample audio processing command."""
    return AudioProcessingCommand(
        song_id="song123",
        user_id="user456",
        command=AudioProcessingCommandType.SPLIT,
        request_id="req789",
        version="1.0",
        params={"audio_path": "minio://audio-bucket/song123.mp3"},  # Use MP3
    )


@pytest.fixture
def event_topic() -> str:
    """Create a unique event topic name for testing."""
    return f"test-events-{uuid.uuid4().hex[:12]}"


@pytest.fixture
def command_topic() -> str:
    """Create a unique command topic name for testing."""
    return f"test-commands-{uuid.uuid4().hex[:12]}"


@pytest.fixture
def source_bucket() -> str:
    """Create a unique audio bucket name for testing."""
    return f"test-audio-{uuid.uuid4().hex[:12]}"


@pytest_asyncio.fixture
async def command_consumer(redpanda_client: RedpandaClient, test_topic: str) -> SeparationCommandConsumer:
    """Create a SeparationCommandConsumer instance with proper cleanup."""
    return SeparationCommandConsumer(
        client=redpanda_client, topic=test_topic, group_id=f"test-consumer-group-{uuid.uuid4().hex[:12]}"
    )


@pytest_asyncio.fixture
async def event_producer(redpanda_client: RedpandaClient, test_topic: str) -> SeparationEventProducer:
    """Create a SeparationEventProducer instance with proper cleanup."""
    return SeparationEventProducer(client=redpanda_client, topic=test_topic)


@pytest_asyncio.fixture
async def command_handler(
    event_producer: SeparationEventProducer,
    command_consumer: SeparationCommandConsumer,
    vocal_bucket: str,
    accompaniment_bucket: str,
    audio_bucket: str,
    test_topic: str,
) -> SeparationCommandHandler:
    """Create a SeparationCommandHandler instance with proper cleanup."""
    return SeparationCommandHandler(
        producer=event_producer,
        consumer=command_consumer,
        vocal_bucket=vocal_bucket,
        accompaniment_bucket=accompaniment_bucket,
        source_bucket=audio_bucket,
        event_topic=test_topic,
        command_topic=test_topic,
        max_concurrent=3,
    )


@pytest_asyncio.fixture
async def stem_separator(minio_client: MinioClient) -> AsyncGenerator[StemSeparator, None]:
    """Create a StemSeparator instance with unique buckets and proper cleanup."""
    vocal_bucket_name = f"test-vocals-{uuid.uuid4().hex[:12]}"
    accompaniment_bucket_name = f"test-accompaniment-{uuid.uuid4().hex[:12]}"

    try:
        # Create unique buckets
        await minio_client.create_bucket(vocal_bucket_name)
        await minio_client.create_bucket(accompaniment_bucket_name)

        # Create separator with unique buckets
        separator = StemSeparator(
            vocal_bucket=vocal_bucket_name, accompaniment_bucket=accompaniment_bucket_name, model_name="spleeter:2stems"
        )

        yield separator

    finally:
        # Clean up buckets and their contents
        for bucket in [vocal_bucket_name, accompaniment_bucket_name]:
            # Clean up all objects in the bucket first
            objects = await minio_client.list_objects(bucket)
            for obj in objects:
                if obj:
                    await minio_client.delete_object(bucket, obj)
            await minio_client.delete_bucket(bucket)


@pytest.fixture(autouse=True)
def cleanup_asyncio_tasks() -> Generator[None, None, None]:
    """Clean up any remaining asyncio tasks after each test."""
    yield
    # Cancel all pending tasks to prevent test interference
    try:
        loop = asyncio.get_running_loop()
        pending_tasks = [task for task in asyncio.all_tasks(loop) if not task.done() and task != asyncio.current_task(loop)]

        if pending_tasks:
            # Cancel all pending tasks
            for task in pending_tasks:
                task.cancel()

            # Wait for all tasks to be cancelled with timeout
            try:
                loop.run_until_complete(asyncio.wait_for(asyncio.gather(*pending_tasks, return_exceptions=True), timeout=5.0))
            except (TimeoutError, asyncio.CancelledError):
                # If timeout occurs, forcefully cancel any remaining tasks
                for task in pending_tasks:
                    if not task.done():
                        task.cancel()
                # Give a brief moment for cancellation to take effect
                loop.run_until_complete(asyncio.sleep(0.1))
    except RuntimeError:
        # No running event loop, skip cleanup
        pass


@pytest_asyncio.fixture(scope="session", autouse=True)
async def cleanup_test_topics() -> AsyncGenerator[None, None]:
    """Clean up any leftover test topics at the end of the test session."""
    yield  # Run after all tests

    # Final cleanup of any leftover test topics
    cleanup_client = None
    try:
        cleanup_client = RedpandaClient(client_id="test-cleanup-client")
        await cleanup_client.connect()

        # List all topics
        all_topics = await cleanup_client.list_topics()

        # Find test topics that start with "test-topic"
        test_topics = [topic for topic in all_topics if topic.startswith("test-topic")]

        if test_topics:
            print(f"\n🧹 Cleaning up {len(test_topics)} leftover test topics: {test_topics}")
            for topic in test_topics:
                try:
                    await cleanup_client.delete_topic(topic)
                    print(f"✅ Deleted leftover topic: {topic}")
                except RedpandaClientError as e:
                    print(f"⚠️  Failed to delete topic {topic}: {e}")
        else:
            print("\n✅ No leftover test topics found")

    except RedpandaClientError as e:
        print(f"\n⚠️  Failed to perform final topic cleanup: {e}")
    finally:
        if cleanup_client and await cleanup_client.is_connected():
            await cleanup_client.disconnect()


"""
@pytest.fixture(autouse=True)
def cleanup_separation_service_handler() -> Generator[None, None, None]:
    '''Clean up the global separation service handler after each test that might use it.'''
    yield
    # Import here to avoid circular imports
    try:
        import asyncio

        from separation_service import cleanup_separation_service

        # Run the cleanup in the event loop if one is available
        try:
            loop = asyncio.get_running_loop()
            if not loop.is_closed():
                loop.run_until_complete(cleanup_separation_service())
        except RuntimeError:
            # No running event loop, create a new one for cleanup
            asyncio.run(cleanup_separation_service())
    except Exception as e:
        # If cleanup fails, don't fail the test
        logger.debug(f"Service cleanup failed: {e}")
"""


@pytest.fixture(scope="session")
def open_strings_wav(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The synthesised six-note test clip (shared/utils/synth_clip.py), rendered once per session."""
    from shared.utils.synth_clip import write_wav

    return write_wav(tmp_path_factory.mktemp("clip") / "guitar-open-strings.wav")


@pytest.fixture(scope="session")
def open_strings_midi(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The reference MIDI file for the clip above."""
    from shared.utils.synth_clip import write_reference_midi

    return write_reference_midi(tmp_path_factory.mktemp("ref") / "guitar-open-strings.mid")
