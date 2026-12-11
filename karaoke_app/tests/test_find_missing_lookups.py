"""What the find-missing job looks up for folder files and catalog songs (real Postgres, a fake internet and storage)."""

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from audio_fixtures import synth_wav
from fakes import FakeStorage
from music_files import PNG, make_wav
from sqlalchemy import text

from catalog import Catalog, SongDoc
from db import make_engine, make_sessions
from find_missing import Lookup
from find_missing_lookups import Lookups, plan
from lookups import LookupFailedError, RateLimiter
from music_index import scan_folder
from music_library import IndexedFile, MusicLibrary
from music_scan import MusicScanner
from settings import get_settings
from shared.schemas.song_package import LyricItem, SongManifest
from store import SongStore

pytestmark = pytest.mark.asyncio

SONG = "00000000-0000-4000-8000-00000000000a"
SUNG = "00000000-0000-4000-8000-00000000000b"
WORDS = "version: '1.0'\nlines:\n- text: round\n  start_ms: 500\n  words:\n  - text: round\n    start_ms: 500\n"


class Internet:
    """LRCLIB, MusicBrainz and the Cover Art Archive: they know "Paper Lanterns" and nothing else."""

    def __init__(self) -> None:
        self.down = False
        self.asked: list[str] = []
        self.client = httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request.url.host)
        if self.down:
            return httpx.Response(503, headers={"Retry-After": "600"})
        if request.url.host == "lrclib.net":
            known = request.url.params["track_name"] == "Paper Lanterns"
            record = {"duration": 2.0, "syncedLyrics": "[00:00.50]round", "hasWordSync": True, "lyricsfile": WORDS}
            return httpx.Response(200, json=[record] if known else [])
        if request.url.host == "musicbrainz.org":
            known = "Paper Lanterns" in request.url.params["query"]
            recording = {"score": 100, "length": 2000, "releases": [{"id": "rel-1", "title": "First Light"}]}
            return httpx.Response(200, json={"recordings": [recording] if known else []})
        return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})


@pytest.fixture
def root(tmp_path: Path) -> Path:
    base = tmp_path / "music"
    make_wav(base / "lanterns.wav", title="Paper Lanterns", artist="The Invented Band", seconds=2.0)
    make_wav(base / "Disc" / "Track 01.wav", title="Track 01", artist="Unknown Artist", sound=synth_wav(1.0))
    (base / "Disc" / "mix.m3u").write_text("#EXTM3U\n#EXTINF:1,Night Choir - Quiet Orbit\nTrack 01.wav\n")
    make_wav(
        base / "done.wav",
        title="Done Already",
        artist="Night Choir",
        album="Kept",
        seconds=2.0,
        art=PNG,
        synced_lyrics=[("la", 100)],
    )
    return base


@pytest_asyncio.fixture
async def library(database_url: str, root: Path) -> AsyncIterator[MusicLibrary]:
    engine = make_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE music_folders, songs CASCADE"))
    index = MusicLibrary(make_sessions(engine))
    await scan_folder(index, root, await index.add_folder(".", "All", "tester"))
    yield index
    await engine.dispose()


@pytest.fixture
def internet() -> Internet:
    return Internet()


@pytest_asyncio.fixture
async def catalog_songs(library: MusicLibrary) -> Catalog:
    return Catalog(library.sessions)


@pytest_asyncio.fixture
async def store(catalog_songs: Catalog) -> SongStore:
    songs = SongStore(FakeStorage(), get_settings())
    for song_id, has_lyrics in ((SONG, False), (SUNG, True)):
        manifest = SongManifest(title="Paper Lanterns", artist="The Invented Band", duration=2.0)
        await songs.put_song(song_id, manifest, synth_wav(1.0), ".wav")
        if has_lyrics:
            await songs.put_lyrics(song_id, [LyricItem(text="round", start=0.5, duration=1.0)])
        await catalog_songs.add(
            song_id, SongDoc(title="Paper Lanterns", artist="The Invented Band", duration=2.0, has_lyrics=has_lyrics)
        )
    return songs


@pytest.fixture
def lookups(library: MusicLibrary, catalog_songs: Catalog, store: SongStore, internet: Internet, root: Path) -> Lookups:
    return Lookups(
        library, catalog_songs, store, internet.client, MusicScanner(root), lrclib=RateLimiter(0), musicbrainz=RateLimiter(0)
    )


async def files(library: MusicLibrary) -> dict[str, IndexedFile]:
    return {f.path: f for f in (await library.search()).files}


async def test_the_plan_lists_only_what_each_file_and_song_lacks(
    library: MusicLibrary, catalog_songs: Catalog, store: SongStore
) -> None:
    indexed = await files(library)
    ids = {path.rsplit("/", 1)[-1]: str(f.file_id) for path, f in indexed.items()}
    names = {v: k for k, v in ids.items()} | {SONG: "bare song", SUNG: "sung song"}
    planned = await plan(library, catalog_songs, store)
    assert sorted((names[x.target_id], x.kind) for x in planned) == [
        ("Track 01.wav", "name"),
        ("bare song", "cover"),
        ("bare song", "lyrics"),
        ("lanterns.wav", "cover"),
        ("lanterns.wav", "lyrics"),
        ("sung song", "cover"),
        ("sung song", "words"),
    ]


async def test_each_planned_lookup_keeps_what_it_finds(
    library: MusicLibrary, catalog_songs: Catalog, store: SongStore, lookups: Lookups
) -> None:
    results = [await lookups(x) for x in await plan(library, catalog_songs, store)]
    assert all(results)
    lantern = (await files(library))["lanterns.wav"]
    assert (lantern.lyrics_kind, lantern.has_word_timing, lantern.art_from, lantern.album) == (
        "synced",
        True,
        "online",
        "First Light",
    )
    assert await library.online_cover(lantern.file_id) == PNG
    bare = await catalog_songs.get(SONG)
    assert bare is not None
    assert (bare.doc.has_lyrics, bare.doc.has_cover) == (True, True)
    assert (bare.doc.model_extra or {})["album"] == "First Light"
    assert await store.get_lyrics(SONG)
    assert await store.get_word_lyrics(SUNG) is not None


async def test_a_second_plan_has_nothing_already_found(
    library: MusicLibrary, catalog_songs: Catalog, store: SongStore, lookups: Lookups
) -> None:
    for lookup in await plan(library, catalog_songs, store):
        await lookups(lookup)
    again = await plan(library, catalog_songs, store)
    assert [x.kind for x in again] == ["name"]  # a name is the host's to choose, so the file still asks


async def test_what_nobody_knows_is_not_found(library: MusicLibrary, lookups: Lookups) -> None:
    track = (await files(library))["Disc/Track 01.wav"]
    for kind in ("lyrics", "cover"):
        assert not await lookups(Lookup("file", str(track.file_id), kind))
    assert not await lookups(Lookup("file", "999999", "lyrics"))  # gone since the plan was made


async def test_a_failed_request_raises_and_nothing_is_remembered(
    library: MusicLibrary, catalog_songs: Catalog, store: SongStore, lookups: Lookups, internet: Internet
) -> None:
    internet.down = True
    lantern = str((await files(library))["lanterns.wav"].file_id)
    for lookup in (
        Lookup("file", lantern, "lyrics"),
        Lookup("file", lantern, "cover"),
        Lookup("song", SONG, "lyrics"),
        Lookup("song", SONG, "cover"),
        Lookup("song", SUNG, "words"),
    ):
        with pytest.raises(LookupFailedError):
            await lookups(lookup)
    planned = await plan(library, catalog_songs, store)
    assert "lyrics" in [x.kind for x in planned if x.target_id == lantern]
    bare = await catalog_songs.get(SONG)
    assert bare is not None
    assert "lyrics_lookup" not in (bare.doc.model_extra or {})


async def test_a_lookup_with_nothing_to_work_on_finds_nothing(
    library: MusicLibrary, catalog_songs: Catalog, store: SongStore, internet: Internet
) -> None:
    unfiled = Lookups(None, catalog_songs, store, internet.client, None, lrclib=RateLimiter(0), musicbrainz=RateLimiter(0))
    track = str((await files(library))["Disc/Track 01.wav"].file_id)
    assert not await unfiled(Lookup("file", track, "lyrics"))  # no folders configured
    scannerless = Lookups(library, catalog_songs, store, internet.client, None)
    assert not await scannerless(Lookup("file", track, "name"))
    assert not await unfiled(Lookup("song", "00000000-0000-4000-8000-0000000000ff", "lyrics"))  # no such song
    await catalog_songs.add("00000000-0000-4000-8000-00000000000c", SongDoc(title="Unstored"))
    assert not await unfiled(Lookup("song", "00000000-0000-4000-8000-00000000000c", "lyrics"))
    assert internet.asked == []


async def test_a_song_lrclib_lacks_gets_no_words_and_is_not_asked_again_soon(
    catalog_songs: Catalog, store: SongStore, internet: Internet
) -> None:
    unknown, sung = "00000000-0000-4000-8000-00000000000d", "00000000-0000-4000-8000-00000000000e"
    for song_id, has_lyrics in ((unknown, False), (sung, True)):
        await store.put_song(song_id, SongManifest(title="Nobody Knows", duration=2.0), synth_wav(1.0), ".wav")
        await catalog_songs.add(song_id, SongDoc(title="Nobody Knows", has_lyrics=has_lyrics, has_cover=True))
    unfiled = Lookups(None, catalog_songs, store, internet.client, None, lrclib=RateLimiter(0), musicbrainz=RateLimiter(0))
    assert not await unfiled(Lookup("song", unknown, "lyrics"))
    assert not await unfiled(Lookup("song", sung, "words"))
    planned = [(x.target_id, x.kind) for x in await plan(None, catalog_songs, store)]
    assert (unknown, "lyrics") not in planned
    assert (unknown, "cover") not in planned  # it has a cover, and nothing to search for an album with
    assert (sung, "words") in planned


async def test_the_plan_passes_over_a_song_whose_title_is_a_placeholder(catalog_songs: Catalog, store: SongStore) -> None:
    placeholder = "00000000-0000-4000-8000-00000000000f"
    await catalog_songs.add(placeholder, SongDoc(title="Track 01"))
    assert placeholder not in [x.target_id for x in await plan(None, catalog_songs, store)]


async def test_a_song_with_a_cover_gets_only_its_album_and_keeps_the_cover(
    catalog_songs: Catalog, store: SongStore, lookups: Lookups
) -> None:
    await catalog_songs.update_doc(SONG, has_cover=True)
    assert await lookups(Lookup("song", SONG, "cover"))
    song = await catalog_songs.get(SONG)
    assert song is not None
    assert (song.doc.model_extra or {})["album"] == "First Light"
    assert await store.get_cover(SONG) is None  # nothing was written over it


@pytest.mark.usefixtures("store")  # the songs it works on
async def test_a_song_with_an_album_gets_its_cover(catalog_songs: Catalog, lookups: Lookups) -> None:
    await catalog_songs.update_doc(SONG, album="Kept")
    assert await lookups(Lookup("song", SONG, "cover"))
    song = await catalog_songs.get(SONG)
    assert song is not None
    assert (song.doc.has_cover, (song.doc.model_extra or {})["album"]) == (True, "Kept")
