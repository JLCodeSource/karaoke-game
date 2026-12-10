"""A refused request tells the caller a fixed message; the caught error, with its text, goes to the log."""

import logging
from collections.abc import Iterator

import pytest
from conftest import AUTH
from fastapi import FastAPI
from fastapi.testclient import TestClient
from helpers import add_song
from test_ingest import URL, files

import api
import lyric_formats
import main
import processing
from lyric_alignment import AlignError
from players import BadInputError
from shared.schemas.song_package import LyricsError
from singing_queue import SongNotReadyError
from store import SongStore

INTERNAL = "connect to redpanda:9092 failed in /app/karaoke_app/store.py, input hunter2-not-a-secret"
LEAKS = ("redpanda", "9092", "/app/", ".py", "hunter2")
HEADERS = AUTH  # the key for the scripts' routes, a host for the rest


class Boom:
    """Stands in for a service whose every method raises ``error``."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    def __getattr__(self, name: str) -> object:
        async def fail(*_: object, **__: object) -> None:
            raise self.error

        return fail


def assert_nothing_leaks(response_text: str, logged: list[logging.LogRecord]) -> None:
    for leak in LEAKS:
        assert leak not in response_text
    assert any(
        "hunter2" in (record.exc_text or "") or (record.exc_info and "hunter2" in str(record.exc_info[1])) for record in logged
    ), "the cause is logged, so an operator can find it"


@pytest.fixture
def app() -> Iterator[FastAPI]:
    made = main.make_app(api_docs=False)
    yield made
    made.dependency_overrides.clear()


def test_a_refused_sign_up_does_not_pass_the_error_text_on(app: FastAPI, logged: list[logging.LogRecord]) -> None:
    app.state.accounts = Boom(BadInputError(INTERNAL))
    response = TestClient(app).post("/api/v1/players", json={"name": "Ann", "password": "a-long-enough-password"})
    assert response.status_code == 422
    assert_nothing_leaks(response.text, logged)


def test_a_refused_guest_score_does_not_pass_the_error_text_on(
    app: FastAPI, logged: list[logging.LogRecord], song_id: str
) -> None:
    app.state.performances = Boom(ValueError(INTERNAL))
    body = {"name": "Ann", "song_id": song_id, "score": 10, "details": {}}
    response = TestClient(app).post("/api/v1/guest-performances", json=body)
    assert response.status_code == 422
    assert_nothing_leaks(response.text, logged)


def test_a_song_that_is_not_ready_does_not_pass_the_error_text_on(
    app: FastAPI, logged: list[logging.LogRecord], song_id: str
) -> None:
    app.state.queue = Boom(SongNotReadyError(INTERNAL))
    response = TestClient(app).post("/api/v1/queue", json={"song_id": song_id, "singers": ["Ann"]})
    assert response.status_code == 409
    assert_nothing_leaks(response.text, logged)


def test_a_lyrics_file_that_cannot_be_read_does_not_pass_the_error_text_on(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, logged: list[logging.LogRecord], lyrics_json: bytes
) -> None:
    def refuse(_: bytes) -> None:
        raise LyricsError(INTERNAL)

    monkeypatch.setattr(lyric_formats, "parse_lyrics", refuse)
    response = client.post(URL, files=files(lyrics=("lyrics.json", lyrics_json)), headers=HEADERS)
    assert response.status_code == 422
    assert_nothing_leaks(response.text, logged)


@pytest.mark.asyncio
async def test_an_alignment_that_fails_does_not_pass_the_error_text_on(
    client: TestClient, store: SongStore, song_id: str, monkeypatch: pytest.MonkeyPatch, logged: list[logging.LogRecord]
) -> None:
    await add_song(store, song_id)

    async def refuse(*_: object) -> None:
        raise AlignError(INTERNAL)

    monkeypatch.setattr(api, "align_song", refuse)
    response = client.post(f"/api/v1/songs/{song_id}/align-lyrics", headers=HEADERS)
    assert response.status_code == 409
    assert_nothing_leaks(response.text, logged)


def test_choosing_stems_does_not_pass_the_error_text_on(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, logged: list[logging.LogRecord], song_id: str
) -> None:
    async def no_stems(*_: object, **__: object) -> None:
        raise processing.NoStemsError(INTERNAL)

    monkeypatch.setattr(processing, "activate", no_stems)
    response = client.put(f"/api/v1/songs/{song_id}/stems/active", json={"option": "fast"}, headers=HEADERS)
    assert response.status_code == 409
    assert_nothing_leaks(response.text, logged)


def test_a_broker_that_is_away_is_logged_with_its_cause_and_the_caller_hears_a_fixed_message(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, logged: list[logging.LogRecord], song_id: str
) -> None:
    async def away(*_: object, **__: object) -> None:
        raise ConnectionError(INTERNAL)

    monkeypatch.setattr(processing, "reprocess", away)
    response = client.post(f"/api/v1/songs/{song_id}/reprocess", headers=HEADERS)
    assert response.status_code == 503
    assert response.json() == {"detail": "Service unavailable"}
    assert_nothing_leaks(response.text, logged)
