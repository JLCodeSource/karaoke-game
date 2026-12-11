"""
Fixtures for the karaoke_app tests.

Unit tests use an in-memory MinIO and a recording publisher (fast; ``make unit-karaoke_app``). Integration tests use
real servers (shared/testing/servers.py, pg.py); the fakes are kept honest by test_real_services.py running the same
checks on both.
"""

import importlib
import json
import os
import uuid
from collections.abc import Generator
from typing import TYPE_CHECKING

import pytest
from fakes import FakePublisher, FakeStorage
from fastapi import Request
from fastapi.testclient import TestClient

import rate_limit
from players import PlayerInfo
from settings import get_settings
from shared.testing.logs import logged  # noqa: F401 - a fixture, found by name
from store import SongStore

if TYPE_CHECKING:
    from players import Accounts

pytest_plugins = ("shared.testing.servers", "pg", "host_api")  # real servers, a throwaway database, the app on them

os.environ["KARAOKE_DISABLE_TRACKER"] = "1"  # the status tracker needs Redpanda; its logic is tested directly
os.environ["KARAOKE_DISABLE_BACKFILL"] = "1"  # the startup backfill needs MinIO; backfill() is tested directly
os.environ["KARAOKE_DISABLE_REQUEUE"] = "1"  # likewise the startup requeue; requeue_stuck() is tested directly

API_KEY = "test-key-not-a-secret"
HOST_TOKEN = "test-host-session-not-a-secret"  # noqa: S105 - a fixed test value, recognised only by TestHosts
HOST_SESSION = {"Cookie": f"karaoke_session={HOST_TOKEN}"}  # a signed-in host, for the host-only routes
AUTH = {"X-API-Key": API_KEY, **HOST_SESSION}  # the key for the scripts' routes, and a host for every other one


class TestHosts:
    """The app's accounts, except that HOST_TOKEN is a host's second-factor session (no database needed for it)."""

    __test__ = False  # not a test class

    def __init__(self, real: "Accounts | None") -> None:
        self.real = real

    async def host_for(self, token: str | None) -> PlayerInfo | None:
        if token == HOST_TOKEN:
            # No player row behind it: the audit keeps the name and no id, as for a host who deleted their account.
            return PlayerInfo("", "Test host")
        return await self.real.host_for(token) if self.real is not None else None

    async def admin_for(self, token: str | None) -> PlayerInfo | None:
        return await self.real.admin_for(token) if self.real is not None else None


def _test_hosts(request: Request) -> TestHosts:
    return TestHosts(getattr(request.app.state, "accounts", None))


@pytest.fixture(autouse=True)
def test_host_session() -> Generator[None]:
    """Let HOST_SESSION through the host-only guard in every test; any other session is checked as usual."""
    get_host_accounts = importlib.import_module("auth").get_host_accounts
    overrides = importlib.import_module("main").app.dependency_overrides
    overrides[get_host_accounts] = _test_hosts
    yield
    overrides.pop(get_host_accounts, None)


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
    "MUSIC_AUTO_ADD",
    "ENRICH_ONLINE",
    "FIND_MISSING_BATCH",
    "FIND_MISSING_PAUSE_SECONDS",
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
    "RATE_LIMIT_SHARED_VIEWS",
    "RATE_LIMIT_EXPORTS",
    "PHONE_ROOM_HOURS",
    "PHONE_IDLE_MINUTES",
    "PHONE_MAX_ROOMS",
    "PHONE_MAX_ROOMS_PER_ADDRESS",
    "PHONE_MAX_FRAME_BYTES",
    "PHONE_MAX_MESSAGES_PER_SECOND",
    "PHONE_MAX_BYTES_PER_SECOND",
    "PHONE_JOIN_ATTEMPTS_PER_WINDOW",
    "SIGN_UP",
    "PHONE_MAX_SEATS",
    "PHONE_SEAT_GRACE_SECONDS",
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
    return AUTH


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
