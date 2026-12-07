"""Word timing from LRCLIB: reading the lyricsfile, storing it beside the lyrics, and using it (no network)."""

import json
import uuid
from collections.abc import Callable

import httpx
import pytest
import pytest_asyncio
from conftest import AUTH
from fakes import FakeCatalog, FakeStorage
from fastapi import FastAPI
from fastapi.testclient import TestClient
from helpers import add_song, finish, use_catalog
from test_lyric_align import SUNG, voice
from test_lyric_alignment_api import wav_bytes

from catalog import SongDoc
from lookups import find_lyrics, parse_lyricsfile
from shared.config import VOCALS_BUCKET
from shared.schemas.lyric_alignment import AlignedLine, WordTimedLyrics
from shared.schemas.song_package import LyricItem
from store import SongStore

HEADERS = AUTH  # the key for the scripts' routes, a host for the rest

# LRCLIB's lyricsfile: lines[].words[] with start_ms only; invented words
LYRICSFILE = """version: '1.0'
metadata:
  title: Test Tune
  artist: Nobody
  duration_ms: 20000
  instrumental: false
lines:
- text: la la la
  start_ms: 2000
  end_ms: 4000
  words:
  - text: 'la '
    start_ms: 2000
  - text: 'la '
    start_ms: 2300
  - text: la
    start_ms: 3400
- text: hey ho
  start_ms: 6000
  end_ms: 7500
  words:
  - text: 'hey '
    start_ms: 6000
  - text: ho
    start_ms: 6900
"""


def record(duration: float = 20.0, *, word_sync: bool = True, lyricsfile: str = LYRICSFILE, rid: int = 1) -> dict[str, object]:
    return {
        "id": rid,
        "trackName": "Test Tune",
        "artistName": "Nobody",
        "duration": duration,
        "instrumental": False,
        "hasWordSync": word_sync,
        "syncedLyrics": "[00:02.00]la la la\n[00:06.00]hey ho",
        "plainLyrics": "la la la\nhey ho",
        "lyricsfile": lyricsfile,
    }


def lrclib(answer: Callable[[httpx.Request], httpx.Response]) -> tuple[httpx.AsyncClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answer(request)

    return httpx.AsyncClient(transport=httpx.MockTransport(handle)), seen


def test_the_lyricsfile_gives_words_that_last_until_the_next_one() -> None:
    lines = parse_lyricsfile(LYRICSFILE)
    assert [(line.text, line.start, line.duration) for line in lines] == [("la la la", 2.0, 2.0), ("hey ho", 6.0, 1.5)]
    assert [(w.text, w.start) for w in lines[0].words] == [("la", 2.0), ("la", 2.3), ("la", 3.4)]
    assert [w.duration for w in lines[0].words] == pytest.approx([0.3, 1.1, 0.6])


@pytest.mark.parametrize("document", ["", "not: [valid", "- a\n- list", "lines: 3", "lines:\n- text: x\n  words: [1, 2]"])
def test_a_lyricsfile_that_is_not_the_expected_shape_gives_no_words(document: str) -> None:
    assert parse_lyricsfile(document) == ()


@pytest.mark.asyncio
async def test_word_timing_is_read_when_the_record_has_it() -> None:
    client, seen = lrclib(lambda _: httpx.Response(200, json=[record()]))
    found = await find_lyrics(client, "Nobody", "Test Tune", 20.0)
    assert found is not None
    assert (found.kind, found.record_id, len(found.word_lines)) == ("synced", 1, 2)
    assert seen[0].headers["user-agent"].startswith("karaoke-game/")


@pytest.mark.asyncio
async def test_without_word_sync_the_line_timing_stays() -> None:
    client, _ = lrclib(lambda _: httpx.Response(200, json=[record(word_sync=False)]))
    found = await find_lyrics(client, "Nobody", "Test Tune", 20.0)
    assert found is not None
    assert found.word_lines == ()
    assert found.text.startswith("[00:02.00]")


@pytest.mark.asyncio
async def test_a_claim_of_word_sync_with_a_useless_lyricsfile_falls_back_to_lines() -> None:
    client, _ = lrclib(lambda _: httpx.Response(200, json=[record(lyricsfile="version: '1.0'")]))
    found = await find_lyrics(client, "Nobody", "Test Tune", 20.0)
    assert found is not None
    assert (found.word_lines, found.kind) == ((), "synced")


@pytest.mark.asyncio
async def test_a_word_timed_record_that_fits_as_well_wins_over_a_closer_one_without() -> None:
    records = [record(20.0, word_sync=False, rid=1), record(21.0, rid=2)]
    client, _ = lrclib(lambda _: httpx.Response(200, json=records))
    found = await find_lyrics(client, "Nobody", "Test Tune", 20.0)
    assert found is not None
    assert (found.record_id, len(found.word_lines)) == (2, 2)
    # but not one that is only approximately the right length
    records = [record(20.0, word_sync=False, rid=1), record(30.0, rid=2)]
    client, _ = lrclib(lambda _: httpx.Response(200, json=records))
    found = await find_lyrics(client, "Nobody", "Test Tune", 20.0)
    assert found is not None
    assert (found.record_id, found.word_lines) == (1, ())


@pytest.mark.asyncio
async def test_a_429_is_waited_out_as_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []

    async def no_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr("lookups.asyncio.sleep", no_sleep)
    answers = [httpx.Response(429, headers={"retry-after": "3"}), httpx.Response(200, json=[record()])]
    client, seen = lrclib(lambda _: answers.pop(0))
    assert (await find_lyrics(client, "Nobody", "Test Tune", 20.0)) is not None
    assert (len(seen), waits) == (2, [3.0])


# --- through the API -------------------------------------------------------------------------------------------


@pytest.fixture
def lookup(client: TestClient) -> Callable[[list[dict[str, object]]], list[httpx.Request]]:
    """Make the API's LRCLIB client answer with these records; returns the requests it will have seen."""
    import deps

    def use(records: list[dict[str, object]]) -> list[httpx.Request]:
        http, seen = lrclib(lambda _: httpx.Response(200, json=records))
        assert isinstance(client.app, FastAPI)
        client.app.dependency_overrides[deps.get_lookup_client] = lambda: http
        return seen

    return use


@pytest_asyncio.fixture
async def song(store: SongStore, storage: FakeStorage, song_id: str, melody_notes: list[dict[str, float]]) -> str:
    await add_song(store, song_id, lyrics=[LyricItem(text=t, start=s - 1.7, duration=d) for t, s, d in SUNG])
    await finish(storage, song_id, melody_notes)
    return song_id


@pytest.mark.asyncio
async def test_word_timing_is_stored_beside_the_lyrics_and_used_by_the_player(
    client: TestClient, song: str, lookup: Callable[[list[dict[str, object]]], list[httpx.Request]]
) -> None:
    lookup([record()])
    response = client.post(f"/api/v1/songs/{song}/lrclib-words", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {"record_id": 1, "fit": "approx", "lines": 2, "words": 5}

    data = client.get(f"/songs/{song}").json()
    assert data["lyrics_aligned"] is False
    assert [w["text"] for w in data["lyric_words"]] == ["la", "la", "la", "hey", "ho"]
    assert data["lyric_words"][2]["start"] == pytest.approx(3.4)
    assert data["lyrics"][1]["start"] == pytest.approx(6.0)
    # the original is kept, and asked for it is what the song serves
    assert json.loads(client.get(f"/data/lyrics/{song}").content)[0]["start"] == pytest.approx(SUNG[0][1] - 1.7)
    plain = client.get(f"/songs/{song}?aligned=false").json()
    assert plain["lyric_words"] is None
    assert plain["lyrics"][0]["start"] == pytest.approx(SUNG[0][1] - 1.7)


@pytest.mark.asyncio
async def test_the_catalog_length_is_used_when_the_manifest_has_none(
    client: TestClient, song: str, lookup: Callable[[list[dict[str, object]]], list[httpx.Request]]
) -> None:
    catalog = FakeCatalog()
    await catalog.add(uuid.UUID(song), SongDoc(title="Test Tune", artist="Nobody", duration=20.0))
    use_catalog(client, catalog)
    lookup([record(60.0, rid=7), record(20.0, rid=8)])
    response = client.post(f"/api/v1/songs/{song}/lrclib-words", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["record_id"] == 8
    assert response.json()["fit"] == "synced"  # a 60 s record would be taken as "approx" if the length were ignored


@pytest.mark.asyncio
async def test_no_word_timing_on_lrclib_stores_nothing(
    client: TestClient, song: str, store: SongStore, lookup: Callable[[list[dict[str, object]]], list[httpx.Request]]
) -> None:
    lookup([record(word_sync=False)])
    assert client.post(f"/api/v1/songs/{song}/lrclib-words", headers=HEADERS).status_code == 404
    assert await store.get_word_lyrics(song) is None


@pytest.mark.asyncio
async def test_word_timing_can_be_discarded(
    client: TestClient, song: str, lookup: Callable[[list[dict[str, object]]], list[httpx.Request]]
) -> None:
    lookup([record()])
    client.post(f"/api/v1/songs/{song}/lrclib-words", headers=HEADERS)
    assert client.delete(f"/api/v1/songs/{song}/lrclib-words", headers=HEADERS).status_code == 204
    assert client.get(f"/songs/{song}").json()["lyric_words"] is None


def test_word_timing_needs_the_key_and_a_song(client: TestClient, song_id: str) -> None:
    assert client.post(f"/api/v1/songs/{song_id}/lrclib-words").status_code == 401
    assert client.post(f"/api/v1/songs/{song_id}/lrclib-words", headers=HEADERS).status_code == 404


@pytest.mark.asyncio
async def test_the_alignment_starts_from_the_word_timing_and_keeps_its_words(
    client: TestClient, store: SongStore, storage: FakeStorage, song: str
) -> None:
    await storage.put_bytes(VOCALS_BUCKET, f"{song}_high_vocals.mp3", wav_bytes(voice(SUNG)))
    early = 1.7
    words = WordTimedLyrics(
        lines=[
            AlignedLine(
                text="la la la",
                start=SUNG[0][1] - early,
                duration=2.0,
                words=[
                    LyricItem(text="la", start=SUNG[0][1] - early, duration=0.3),
                    LyricItem(text="la", start=SUNG[0][1] - early + 0.3, duration=1.1),
                    LyricItem(text="la", start=SUNG[0][1] - early + 1.4, duration=0.6),
                ],
            ),
            AlignedLine(
                text="hey ho",
                start=SUNG[1][1] - early,
                duration=1.5,
                words=[
                    LyricItem(text="hey", start=SUNG[1][1] - early, duration=0.9),
                    LyricItem(text="ho", start=SUNG[1][1] - early + 0.9, duration=0.6),
                ],
            ),
        ]
    )
    await store.put_word_lyrics(song, words)
    assert client.post(f"/api/v1/songs/{song}/align-lyrics", headers=HEADERS).status_code == 200
    data = client.get(f"/songs/{song}").json()
    assert data["lyrics_aligned"] is True
    assert len(data["lyrics"]) == 2  # the word timing's lines, not the four of the original lyrics
    first = data["lyric_words"][:3]
    assert first[0]["start"] == pytest.approx(SUNG[0][1], abs=0.15)
    # LRCLIB's uneven spacing is kept (the middle "la" is the long one), not spread by letter count
    assert first[1]["duration"] > 2 * first[0]["duration"]


def test_words_and_lines_stamped_at_the_same_moment_keep_a_positive_length() -> None:
    document = """lines:
- text: ha ha
  start_ms: 2000
  end_ms: 2000
  words:
  - text: 'ha '
    start_ms: 2000
  - text: ha
    start_ms: 2000
"""
    (line,) = parse_lyricsfile(document)
    assert [w.text for w in line.words] == ["ha", "ha"]
    assert all(w.duration > 0 for w in line.words)
    assert line.duration > 0
    LyricItem(text=line.text, start=line.start, duration=line.duration)
