"""Aligning a song's lyrics to its vocal stem through the API, with a synthesised voice and a known offset."""

import io
import json
import wave

import numpy as np
import pytest
import pytest_asyncio
from conftest import AUTH
from fakes import FakeStorage
from fastapi.testclient import TestClient
from helpers import add_song, finish
from test_lyric_align import RATE, SUNG, voice

from shared.config import VOCALS_BUCKET
from shared.schemas.song_package import LyricItem
from store import SongStore

HEADERS = AUTH  # the key for the scripts' routes, a host for the rest
EARLY = 1.7  # the stored lyrics sit this much before the singing


def wav_bytes(samples: np.ndarray) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    return out.getvalue()


@pytest_asyncio.fixture
async def song(store: SongStore, storage: FakeStorage, song_id: str, melody_notes: list[dict[str, float]]) -> str:
    lyrics = [LyricItem(text=t, start=s - EARLY, duration=d) for t, s, d in SUNG]
    await add_song(store, song_id, lyrics=lyrics)
    await finish(storage, song_id, melody_notes)
    await storage.put_bytes(VOCALS_BUCKET, f"{song_id}_high_vocals.mp3", wav_bytes(voice(SUNG)))  # ffmpeg sniffs the format
    return song_id


@pytest.mark.asyncio
async def test_alignment_is_stored_beside_the_lyrics_and_used_by_the_song(client: TestClient, song: str) -> None:
    before = client.get(f"/songs/{song}").json()
    assert before["lyrics_aligned"] is False
    assert before["lyrics"][0]["start"] == pytest.approx(SUNG[0][1] - EARLY)

    response = client.post(f"/api/v1/songs/{song}/align-lyrics", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["offset"] == pytest.approx(EARLY, abs=0.1)
    assert response.json()["lines"] == len(SUNG)

    after = client.get(f"/songs/{song}").json()
    assert after["lyrics_aligned"] is True
    for line, (text, start, _) in zip(after["lyrics"], SUNG, strict=True):
        assert (line["text"], line["start"]) == (text, pytest.approx(start, abs=0.15))
    assert [w["text"] for w in after["lyric_words"][:3]] == ["la", "la", "la"]

    # the original is kept: still served by /data/lyrics, and by the song when asked for it
    original = json.loads(client.get(f"/data/lyrics/{song}").content)
    assert original[0]["start"] == pytest.approx(SUNG[0][1] - EARLY)
    assert client.get(f"/songs/{song}?aligned=false").json()["lyrics_aligned"] is False


@pytest.mark.asyncio
async def test_alignment_can_be_discarded(client: TestClient, song: str) -> None:
    client.post(f"/api/v1/songs/{song}/align-lyrics", headers=HEADERS)
    assert client.delete(f"/api/v1/songs/{song}/align-lyrics", headers=HEADERS).status_code == 204
    assert client.get(f"/songs/{song}").json()["lyrics_aligned"] is False


def test_needs_the_api_key(client: TestClient, song_id: str) -> None:
    assert client.post(f"/api/v1/songs/{song_id}/align-lyrics").status_code == 401


def test_unknown_song_is_404(client: TestClient, song_id: str) -> None:
    assert client.post(f"/api/v1/songs/{song_id}/align-lyrics", headers=HEADERS).status_code == 404


@pytest.mark.asyncio
async def test_no_lyrics_or_no_stem_is_409(client: TestClient, store: SongStore, song_id: str) -> None:
    await add_song(store, song_id)
    assert client.post(f"/api/v1/songs/{song_id}/align-lyrics", headers=HEADERS).status_code == 409


@pytest.mark.asyncio
async def test_a_result_that_crushes_the_lines_is_refused_and_the_times_kept(
    client: TestClient,
    store: SongStore,
    storage: FakeStorage,
    song_id: str,
    melody_notes: list[dict[str, float]],
) -> None:
    lyrics = [LyricItem(text=f"word {i}", start=1.0 + i, duration=1.0) for i in range(8)]
    await add_song(store, song_id, lyrics=lyrics)
    await finish(storage, song_id, melody_notes)
    # all the singing the stem has is a blip at its very start, so the best global shift moves every line before it
    blip = wav_bytes(voice([("oh", 0.0, 0.5)]))
    await storage.put_bytes(VOCALS_BUCKET, f"{song_id}_high_vocals.mp3", blip)

    response = client.post(f"/api/v1/songs/{song_id}/align-lyrics", headers=HEADERS)

    assert response.status_code == 409
    after = client.get(f"/songs/{song_id}").json()
    assert after["lyrics_aligned"] is False
    assert [line["start"] for line in after["lyrics"]] == [item.start for item in lyrics]
