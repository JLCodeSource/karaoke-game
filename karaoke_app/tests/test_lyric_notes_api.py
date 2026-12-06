"""GET /songs/{id}/lyric-notes: each timed word with the melody notes it overlaps (syllable per note)."""

import pytest
import pytest_asyncio
from conftest import API_KEY
from fakes import FakeCatalog, FakeStorage
from fastapi.testclient import TestClient
from helpers import add_song, finish, use_catalog

from catalog import SongDoc
from shared.schemas.lyric_alignment import AlignedLine, AlignedLyrics, WordTimedLyrics
from shared.schemas.song_package import LyricItem
from store import SongStore

HEADERS = {"X-API-Key": API_KEY}


def line(*words: tuple[str, float, float]) -> AlignedLine:
    items = [LyricItem(text=t, start=s, duration=d) for t, s, d in words]
    return AlignedLine(
        text=" ".join(w.text for w in items),
        start=items[0].start,
        duration=items[-1].start + items[-1].duration - items[0].start,
        words=items,
    )


@pytest_asyncio.fixture
async def song(store: SongStore, storage: FakeStorage, song_id: str, melody_notes: list[dict[str, float]]) -> str:
    await add_song(store, song_id)
    await finish(storage, song_id, melody_notes)  # two notes: 0-1 s (pitch 60) and 1-2 s (pitch 62)
    return song_id


@pytest.mark.asyncio
async def test_words_of_lrclib_come_back_with_their_notes(client: TestClient, store: SongStore, song: str) -> None:
    await store.put_word_lyrics(song, WordTimedLyrics(lines=[line(("hello", 0.0, 2.0)), line(("hey", 3.0, 1.0))]))
    response = client.get(f"/songs/{song}/lyric-notes")
    assert response.status_code == 200
    body = response.json()
    assert (body["song_id"], body["source"]) == (song, "lrclib")
    first, second = body["words"]
    assert (first["text"], first["line"], first["notes"]) == ("hello", 0, [0, 1])
    assert [(s["text"], s["note"]) for s in first["syllables"]] == [("hel", 0), ("lo", 1)]
    assert (second["text"], second["line"], second["notes"], second["syllables"]) == ("hey", 1, [], [])


@pytest.mark.asyncio
async def test_words_from_an_uploaded_lyrics_file_say_so(client: TestClient, store: SongStore, song: str) -> None:
    await store.put_word_lyrics(song, WordTimedLyrics(lines=[line(("hello", 0.0, 2.0))], source="file"))
    assert client.get(f"/songs/{song}/lyric-notes").json()["source"] == "file"


@pytest.mark.asyncio
async def test_the_alignment_is_used_in_preference_to_lrclibs_words(client: TestClient, store: SongStore, song: str) -> None:
    await store.put_word_lyrics(song, WordTimedLyrics(lines=[line(("late", 5.0, 1.0))]))
    await store.put_aligned_lyrics(
        song, AlignedLyrics(lines=[line(("la", 0.0, 1.0), ("li", 1.0, 1.0))], offset=0.0, confidence=0.9)
    )
    body = client.get(f"/songs/{song}/lyric-notes").json()
    assert body["source"] == "aligned"
    assert [(w["text"], w["notes"]) for w in body["words"]] == [("la", [0]), ("li", [1])]


@pytest.mark.asyncio
async def test_the_corrected_notes_are_the_ones_mapped(client: TestClient, store: SongStore, song: str) -> None:
    await store.put_word_lyrics(song, WordTimedLyrics(lines=[line(("la", 0.0, 2.0))]))
    await store.put_edited_melody(song, [{"pitch": 64, "start": 0.0, "duration": 2.0}])
    assert client.get(f"/songs/{song}/lyric-notes").json()["words"][0]["notes"] == [0]


@pytest.mark.asyncio
async def test_the_songs_lyric_offset_is_applied(client: TestClient, store: SongStore, song: str) -> None:
    catalog = FakeCatalog()
    use_catalog(client, catalog)
    await catalog.add(song, SongDoc(title="Test Tune", lyric_offset=1.0))
    await store.put_word_lyrics(song, WordTimedLyrics(lines=[line(("la", 0.0, 1.0))]))
    word = client.get(f"/songs/{song}/lyric-notes").json()["words"][0]
    assert (word["start"], word["notes"]) == (1.0, [1])


@pytest.mark.asyncio
async def test_a_song_without_word_timing_is_409(client: TestClient, song: str) -> None:
    response = client.get(f"/songs/{song}/lyric-notes")
    assert response.status_code == 409
    assert "word timing" in response.json()["detail"]


@pytest.mark.asyncio
async def test_a_song_without_notes_is_409(client: TestClient, store: SongStore, song_id: str) -> None:
    await add_song(store, song_id)
    await store.put_word_lyrics(song_id, WordTimedLyrics(lines=[line(("la", 0.0, 1.0))]))
    response = client.get(f"/songs/{song_id}/lyric-notes")
    assert response.status_code == 409
    assert "notes" in response.json()["detail"]


def test_unknown_song_is_404(client: TestClient, song_id: str) -> None:
    assert client.get(f"/songs/{song_id}/lyric-notes").status_code == 404
