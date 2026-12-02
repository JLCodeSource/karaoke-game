"""
Fixtures for the karaoke_app tests.

Unit tests use an in-memory MinIO and a recording publisher (fast; ``make unit-karaoke_app``). Integration tests use
real servers (shared/testing/servers.py, pg.py); the fakes are kept honest by test_real_services.py running the same
checks on both.
"""

import importlib
import json
import logging
import os
import uuid
from collections.abc import Generator, Iterator

import pytest
from fakes import FakePublisher, FakeStorage
from fastapi.testclient import TestClient

import rate_limit
from settings import get_settings
from store import SongStore

pytest_plugins = ("shared.testing.servers", "pg")  # real servers for the integration tests, and the throwaway database

os.environ["KARAOKE_DISABLE_TRACKER"] = "1"  # the status tracker needs Redpanda; its logic is tested directly
os.environ["KARAOKE_DISABLE_BACKFILL"] = "1"  # the startup backfill needs MinIO; backfill() is tested directly
os.environ["KARAOKE_DISABLE_REQUEUE"] = "1"  # likewise the startup requeue; requeue_stuck() is tested directly

API_KEY = "test-key-not-a-secret"

# Every variable settings.get_settings() reads. A developer's shell or the repo-root .env (loaded at import by
# shared.utils.minio) may set any of them, so each test starts without them.
SETTINGS_ENV = (
    "MINIO_SOURCE_BUCKET",
    "MINIO_LYRICS_BUCKET",
    "MINIO_VOCALS_BUCKET",
    "MINIO_ACCOMPANIMENT_BUCKET",
    "MINIO_MELODY_BUCKET",
    "MINIO_RECORDINGS_BUCKET",
    "MINIO_PITCH_TRACES_BUCKET",
    "AUDIO_COMMAND_TOPIC",
    "LYRICS_EVENT_TOPIC",
    "MAX_UPLOAD_MB",
    "PITCH_TRACE_MAX_BYTES",
    "DATABASE_URL",
    "MUSIC_ROOT",
    "ENRICH_ONLINE",
    "KARAOKE_HOST",
    "KARAOKE_HTTPS",
    "HTTPS_PORT",
    "CORS_ORIGINS",
    "API_DOCS",
    "RATE_LIMIT_WINDOW_SECONDS",
    "RATE_LIMIT_QUEUE",
    "RATE_LIMIT_GUEST_SCORES",
    "RATE_LIMIT_PHONE_ROOMS",
    "RATE_LIMIT_SIGN_UP",
)


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in SETTINGS_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KARAOKE_API_KEY", API_KEY)


@pytest.fixture(autouse=True)
def _fresh_rate_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test starts with no requests counted against any address."""
    monkeypatch.setattr(rate_limit, "windows", rate_limit.SlidingWindow())


@pytest.fixture
def storage() -> FakeStorage:
    return FakeStorage()


@pytest.fixture
def store(storage: FakeStorage) -> SongStore:
    return SongStore(storage, get_settings())


@pytest.fixture
def publisher() -> FakePublisher:
    return FakePublisher()


@pytest.fixture
def client(store: SongStore, publisher: FakePublisher) -> Generator[TestClient]:
    deps = importlib.import_module("deps")  # imported here so this conftest works before the app module exists
    app = importlib.import_module("main").app
    app.dependency_overrides[deps.get_store] = lambda: store
    app.dependency_overrides[deps.get_publisher] = lambda: publisher
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def auth() -> dict[str, str]:
    return {"X-API-Key": API_KEY}


@pytest.fixture
def song_id() -> str:
    return str(uuid.uuid4())


@pytest.fixture
def lyrics_json() -> bytes:
    return json.dumps(
        [{"text": "la la la", "start": 0.0, "duration": 1.0}, {"text": "ta da ta", "start": 1.0, "duration": 1.0}]
    ).encode()


@pytest.fixture
def melody_notes() -> list[dict[str, float]]:
    return [{"pitch": 60, "start": 0.0, "duration": 1.0}, {"pitch": 62, "start": 1.0, "duration": 1.0}]


@pytest.fixture
def logged() -> Iterator[list[logging.LogRecord]]:
    """The records the shared logger gets while a test runs."""
    records: list[logging.LogRecord] = []

    class Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    logger = logging.getLogger("karaoke")
    handler = Collect()
    logger.addHandler(handler)
    yield records
    logger.removeHandler(handler)
