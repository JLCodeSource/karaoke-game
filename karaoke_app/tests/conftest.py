"""Fixtures for the karaoke_app unit tests: an in-memory MinIO, a recording publisher and a client wired to both."""

import importlib
import json
import os
import uuid
from collections.abc import Generator

import pytest
from fakes import FakePublisher, FakeStorage
from fastapi.testclient import TestClient

from settings import get_settings
from store import SongStore

pytest_plugins = ("pg",)  # the throwaway Postgres fixtures

os.environ["KARAOKE_DISABLE_TRACKER"] = "1"  # the status tracker needs Redpanda; its logic is tested directly
os.environ["KARAOKE_DISABLE_BACKFILL"] = "1"  # the startup backfill needs MinIO; backfill() is tested directly
os.environ["KARAOKE_DISABLE_REQUEUE"] = "1"  # likewise the startup requeue; requeue_stuck() is tested directly

API_KEY = "test-key-not-a-secret"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KARAOKE_API_KEY", API_KEY)
    monkeypatch.delenv("MAX_UPLOAD_MB", raising=False)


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
