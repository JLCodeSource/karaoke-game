"""Hostile uploads and file names: content that lies about its type, size caps and paths that try to leave their root.

See docs/security/uploads-and-paths.md for the entry points and what each one enforces.
"""

import io
import json
import re
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import unquote

import pytest
from audio_fixtures import MP3, WAV, wav_declaring
from fakes import FakePublisher, FakeStorage
from fastapi.testclient import TestClient
from helpers import add_song, padded_json
from music_files import PNG, make_wav

from music_scan import MusicScanner
from settings import get_settings
from store import SongStore

URL = "/api/v1/songs"
Upload = tuple[str, io.BytesIO]


def package(audio: tuple[str, bytes], **extra: tuple[str, bytes]) -> dict[str, Upload]:
    parts = {"manifest": ("manifest.json", json.dumps({"title": "Invented Tune"}).encode()), "audio": audio, **extra}
    return {name: (filename, io.BytesIO(data)) for name, (filename, data) in parts.items()}


# content that does not match its claimed type ------------------------------------------------------------------


def test_real_synthesised_audio_is_accepted(client: TestClient, auth: dict[str, str]) -> None:
    assert client.post(URL, files=package(("tune.wav", WAV)), headers=auth).status_code == 201
    assert client.post(URL, files=package(("tune.mp3", MP3)), headers=auth).status_code == 201


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("tune.mp3", WAV),  # a WAV file calling itself MP3
        ("tune.wav", MP3),
        ("tune.flac", WAV),
        ("tune.mp3", b"<html>not audio at all</html>" * 10),
        ("tune.wav", WAV[:30]),  # cut off inside its header
        ("tune.mp3", MP3[:20]),
    ],
    ids=["wav-as-mp3", "mp3-as-wav", "wav-as-flac", "text-as-mp3", "truncated-wav-header", "truncated-mp3-header"],
)
def test_audio_whose_content_is_not_its_type_is_refused(
    client: TestClient, auth: dict[str, str], storage: FakeStorage, publisher: FakePublisher, name: str, data: bytes
) -> None:
    response = client.post(URL, files=package((name, data)), headers=auth)
    assert response.status_code == 415, response.text
    assert "not" in response.json()["detail"]
    assert storage.objects == {}
    assert publisher.sent == []


def test_audio_cut_short_after_its_header_is_accepted_for_the_pipeline_to_decode(
    client: TestClient, auth: dict[str, str]
) -> None:
    """The decoders read what is there (a shorter song); the separation tests cover files they cannot read."""
    assert client.post(URL, files=package(("tune.wav", WAV[: len(WAV) // 3])), headers=auth).status_code == 201


def test_stems_that_are_not_mp3_inside_are_refused(client: TestClient, auth: dict[str, str]) -> None:
    stems = {"vocals": ("v.mp3", WAV), "accompaniment": ("a.mp3", MP3)}
    assert client.post(URL, files=package(("tune.wav", WAV), **stems), headers=auth).status_code == 415
    good = {"vocals": ("v.mp3", MP3), "accompaniment": ("a.mp3", MP3)}
    assert client.post(URL, files=package(("tune.wav", WAV), **good), headers=auth).status_code == 201


# size caps: one byte over each is refused, the cap itself is not ---------------------------------------------------

TINY_CAP_MB = "0.01"  # 10485 bytes: MAX_UPLOAD_MB caps each audio part
TINY_CAP = int(float(TINY_CAP_MB) * 1024 * 1024)


@pytest.fixture
def music(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "music"
    make_wav(root / "tune.wav", title="Invented Tune")
    monkeypatch.setenv("MUSIC_ROOT", str(root))
    return root


@pytest.mark.parametrize("part", ["audio", "vocals", "accompaniment"])
def test_each_audio_part_over_the_cap_is_refused_by_one_byte(
    client: TestClient, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch, part: str
) -> None:
    monkeypatch.setenv("MAX_UPLOAD_MB", TINY_CAP_MB)

    def post(size: int) -> int:
        parts = {"audio": ("tune.mp3", MP3), "vocals": ("v.mp3", MP3), "accompaniment": ("a.mp3", MP3)}
        parts[part] = (parts[part][0], MP3 + bytes(size - len(MP3)))  # MP3 frames then silence: still audio
        return client.post(URL, files=package(parts.pop("audio"), **parts), headers=auth).status_code

    assert post(TINY_CAP) == 201
    assert post(TINY_CAP + 1) == 413


def test_an_upload_with_every_part_at_its_cap_and_a_cover_is_not_cut_off_by_the_body_limit(
    client: TestClient, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cover is a part of the song upload: the body cap leaves room for it beside three full audio parts."""
    cover_cap = 3 * 1024 * 1024  # more than the 2 MiB of slack for the manifest, lyrics and framing
    monkeypatch.setenv("MAX_UPLOAD_MB", TINY_CAP_MB)
    monkeypatch.setenv("MAX_COVER_BYTES", str(cover_cap))
    full = MP3 + bytes(TINY_CAP - len(MP3))
    parts = {
        "vocals": ("v.mp3", full),
        "accompaniment": ("a.mp3", full),
        "cover": ("cover.png", PNG + bytes(cover_cap - len(PNG))),
    }
    response = client.post(URL, files=package(("tune.mp3", full), **parts), headers=auth)
    assert response.status_code == 201, response.text


def test_the_manifest_over_its_cap_is_refused_by_one_byte(client: TestClient, auth: dict[str, str]) -> None:
    cap = get_settings().max_manifest_bytes

    def post(size: int) -> int:
        manifest = ("manifest.json", padded_json({"title": "Invented Tune"}, size))
        files = package(("tune.wav", WAV))
        files["manifest"] = (manifest[0], io.BytesIO(manifest[1]))
        return client.post(URL, files=files, headers=auth).status_code

    assert post(cap) == 201
    assert post(cap + 1) == 413


def test_the_lyrics_over_their_cap_are_refused_by_one_byte(client: TestClient, auth: dict[str, str]) -> None:
    cap = get_settings().max_lyrics_bytes

    def post(size: int) -> int:
        lyrics = padded_json([{"text": "la", "start": 0, "duration": 1}], size)
        return client.post(URL, files=package(("tune.wav", WAV), lyrics=("lyrics.json", lyrics)), headers=auth).status_code

    assert post(cap) == 201
    assert post(cap + 1) == 413


# melody upload and music folder routes -----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_melody_edit_one_note_over_its_cap_is_refused(
    client: TestClient, auth: dict[str, str], store: SongStore
) -> None:
    from models import MelodyEdit

    cap = MelodyEdit.model_fields["notes"].metadata[0].max_length
    song_id = str(uuid.uuid4())
    await add_song(store, song_id)
    note = {"pitch": 60, "start": 0, "duration": 1}
    url = f"/api/v1/songs/{song_id}/melody"
    assert client.put(url, json={"notes": [note] * cap}, headers=auth).status_code == 200
    assert client.put(url, json={"notes": [note] * (cap + 1)}, headers=auth).status_code == 422


MUSIC_PATH_ROUTES = ["/api/v1/music/art", "/api/v1/music/found-art"]


@pytest.mark.usefixtures("music")
@pytest.mark.parametrize("route", MUSIC_PATH_ROUTES)
def test_a_music_path_one_character_over_its_cap_is_refused(client: TestClient, route: str) -> None:
    assert client.get(route, params={"path": "a" * 1000}).status_code == 404
    assert client.get(route, params={"path": "a" * 1001}).status_code == 422


@pytest.mark.usefixtures("music")
def test_an_enrich_path_one_character_over_its_cap_is_refused(client: TestClient) -> None:
    assert client.post("/api/v1/music/enrich", json={"path": "a" * 1001}).status_code == 422


def test_a_lyrics_sidecar_over_its_cap_is_ignored(tmp_path: Path) -> None:
    song = make_wav(tmp_path / "tune.wav", title="Invented Tune")
    sidecar = song.with_suffix(".lrc")
    line = "[00:01.00]la\n"

    def lyrics_from() -> str | None:
        return MusicScanner(tmp_path).scan()[0].lyrics_from

    sidecar.write_text(line + " " * (get_settings().max_sidecar_bytes - len(line)))
    assert lyrics_from() == "lrc file"
    sidecar.write_text(line + " " * (get_settings().max_sidecar_bytes + 1 - len(line)))
    assert lyrics_from() is None


def test_a_folder_cover_over_its_cap_is_not_served(tmp_path: Path) -> None:
    make_wav(tmp_path / "tune.wav", title="Invented Tune")
    cover = tmp_path / "cover.png"
    cover.write_bytes(PNG + bytes(get_settings().max_cover_bytes - len(PNG)))
    scanner = MusicScanner(tmp_path)
    assert scanner.art("tune.wav") is not None
    cover.write_bytes(PNG + bytes(get_settings().max_cover_bytes + 1 - len(PNG)))
    assert scanner.art("tune.wav") is None
    assert scanner.scan()[0].art_from is None


# song ids, stem names and upload file names never become part of a path ---------------------------------------------

REAL_ID = "0e22e038-5bec-4e9b-bdfd-4a0ea0272d3b"
HOSTILE_IDS = [
    "%2e%2e",  # (a bare .. is collapsed by the HTTP client before it is sent)
    "..%2f..%2fetc%2fpasswd",  # encoded separators
    "%2e%2e%2f%2e%2e%2fetc",
    "%2fetc%2fpasswd",  # absolute
    "..%5c..%5cwindows",  # backslashes
    f"{REAL_ID}%0a",  # a trailing newline slips past a `$` anchor
    f"{REAL_ID}%00.json",
    REAL_ID.upper(),
    f"{REAL_ID}.manifest",
    "a" * 5000,
]
SAFE_KEY = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}[A-Za-z0-9._-]*$")


@pytest.fixture
def touched(storage: FakeStorage, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every object key the storage was asked about, however it was asked."""
    keys: list[str] = []
    for method in ("get_object", "object_exists", "delete_object", "put_bytes"):
        original = getattr(storage, method)

        async def spy(
            bucket: str, key: str, *args: object, _original: Callable[..., Awaitable[object]] = original, **kwargs: object
        ) -> object:
            keys.append(key)
            return await _original(bucket, key, *args, **kwargs)

        monkeypatch.setattr(storage, method, spy)
    return keys


READ_ROUTES = [
    "/songs/{}",
    "/songs/{}/status",
    "/songs/{}/lyric-notes",
    "/data/lyrics/{}",
    "/data/melody/{}",
    "/data/accompaniment/{}",
    "/data/vocals/{}",
    "/data/stems/{}/high/drums",
    "/api/v1/songs/{}/stems",
    "/api/v1/songs/{}/melody",
]
WRITE_ROUTES: list[tuple[str, str, dict[str, object] | None]] = [
    ("PUT", "/api/v1/songs/{}/melody", {"notes": []}),
    ("DELETE", "/api/v1/songs/{}/melody", None),
    ("DELETE", "/api/v1/songs/{}", None),
    ("POST", "/api/v1/songs/{}/reprocess", None),
    ("POST", "/api/v1/songs/{}/align-lyrics", None),
    ("POST", "/api/v1/songs/{}/lyrics", None),
    ("PUT", "/api/v1/songs/{}/stems/active", {"option": "high"}),
    ("PUT", "/api/v1/songs/{}/lyric-offset", {"seconds": 1}),
]


@pytest.mark.parametrize("hostile", HOSTILE_IDS)
def test_a_hostile_song_id_names_no_song_and_reaches_no_object_key(
    client: TestClient, auth: dict[str, str], touched: list[str], hostile: str
) -> None:
    for route in READ_ROUTES:
        assert client.get(route.format(hostile)).status_code == 404, route
    for method, route, body in WRITE_ROUTES:
        response = client.request(method, route.format(hostile), json=body, headers=auth)
        assert response.status_code in (404, 405), (method, route, response.text)  # 405: a %2f made it no song route
    assert touched == [], "a hostile id must be refused before any object is looked up"


@pytest.mark.asyncio
@pytest.mark.parametrize("option", ["..", "..%2f..%2fx", "high%2f..%2f..", "%2fetc", "nope", "high%00"])
async def test_a_hostile_option_or_stem_name_reaches_no_object_key(
    client: TestClient, store: SongStore, touched: list[str], option: str
) -> None:
    await add_song(store, REAL_ID)
    touched.clear()
    for url in (
        f"/data/stems/{REAL_ID}/{option}/drums",
        f"/data/stems/{REAL_ID}/high/{option}",
        f"/data/vocals/{REAL_ID}?option={option}",
        f"/data/accompaniment/{REAL_ID}?option={option}",
    ):
        assert client.get(url).status_code == 404, url
    assert all(SAFE_KEY.match(key) for key in touched), touched


@pytest.mark.parametrize(
    "filename", ["../../etc/passwd.wav", "/abs/tune.wav", "a/b/../../c.wav", "tune.wav/", "..\\..\\x.wav"]
)
def test_an_upload_file_name_never_becomes_part_of_an_object_key(
    client: TestClient, auth: dict[str, str], storage: FakeStorage, filename: str
) -> None:
    response = client.post(URL, files=package((filename, WAV)), headers=auth)
    assert response.status_code in (201, 415), response.text  # a name is used only for its extension
    assert all(SAFE_KEY.match(key) for _, key in storage.objects), list(storage.objects)


# music folder paths ---------------------------------------------------------------------------------------------------

HOSTILE_MUSIC_PATHS = [
    "../outside.wav",
    "sub/../../outside.wav",
    "/etc/passwd",
    "%2e%2e%2foutside.wav",  # encoded separators, sent raw so the server decodes them
    "..%2f..%2foutside.wav",
    "sub%2f..%2f..%2foutside.wav",
    "%2fetc%2fpasswd",
    "tune.wav%00.png",
    "%00",
    "link-to-outside.wav",  # a symlink to a file outside the folder
    "linked-dir/outside.wav",  # a symlinked folder
]


@pytest.fixture
def folder_with_outsider(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "music"
    make_wav(root / "tune.wav", title="Invented Tune")
    (root / "sub").mkdir()
    outside = tmp_path / "outside"
    make_wav(outside / "outside.wav", title="Elsewhere", art=PNG)
    make_wav(tmp_path / "outside.wav", title="Elsewhere")
    (root / "link-to-outside.wav").symlink_to(outside / "outside.wav")
    (root / "linked-dir").symlink_to(outside, target_is_directory=True)
    monkeypatch.setenv("MUSIC_ROOT", str(root))
    monkeypatch.setenv("ENRICH_ONLINE", "1")  # a refused path must never get as far as a lookup
    return root


@pytest.mark.usefixtures("folder_with_outsider")
@pytest.mark.parametrize("path", HOSTILE_MUSIC_PATHS)
def test_a_hostile_music_path_is_refused_by_the_art_and_enrich_routes(client: TestClient, path: str) -> None:
    art = client.get(f"/api/v1/music/art?path={path}")
    assert art.status_code == 400, art.text
    enrich = client.post("/api/v1/music/enrich", json={"path": unquote(path)})
    assert enrich.status_code == 400, enrich.text


@pytest.mark.usefixtures("folder_with_outsider")
def test_the_listing_leaves_symlinks_out_of_the_folder_out(client: TestClient) -> None:
    assert [f["path"] for f in client.get("/api/v1/music").json()["files"]] == ["tune.wav"]


def test_a_symlinked_lyrics_sidecar_pointing_out_of_the_folder_is_not_read(tmp_path: Path) -> None:
    root = tmp_path / "music"
    song = make_wav(root / "tune.wav", title="Invented Tune")
    secret = tmp_path / "secret.lrc"
    secret.write_text("[00:01.00]not for you\n")
    song.with_suffix(".lrc").symlink_to(secret)
    assert MusicScanner(root).scan()[0].lyrics_from is None


def test_a_symlinked_cover_pointing_out_of_the_folder_is_not_served(tmp_path: Path) -> None:
    root = tmp_path / "music"
    make_wav(root / "tune.wav", title="Invented Tune")
    secret = tmp_path / "private.png"
    secret.write_bytes(PNG)
    (root / "cover.png").symlink_to(secret)
    scanner = MusicScanner(root)
    assert scanner.art("tune.wav") is None
    assert scanner.scan()[0].art_from is None


# audio that declares more than the pipeline can decode ----------------------------------------------------------------


def test_audio_declaring_more_than_its_length_cap_is_refused_by_one_second(
    client: TestClient, auth: dict[str, str], storage: FakeStorage, publisher: FakePublisher
) -> None:
    cap = get_settings().max_audio_seconds

    ok = client.post(URL, files=package(("tune.wav", wav_declaring(cap))), headers=auth)
    assert ok.status_code == 201, ok.text
    storage.objects.clear()
    publisher.sent.clear()
    over = client.post(URL, files=package(("tune.wav", wav_declaring(cap + 1))), headers=auth)
    assert over.status_code == 413, over.text
    assert "longer" in over.json()["detail"]
    assert storage.objects == {}
    assert publisher.sent == []


def test_a_header_promising_hours_in_a_few_kilobytes_is_refused(client: TestClient, auth: dict[str, str]) -> None:
    bomb = wav_declaring(4 * 3600)
    assert len(bomb) < 4096
    assert client.post(URL, files=package(("tune.wav", bomb)), headers=auth).status_code == 413
