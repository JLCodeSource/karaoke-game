"""POST /api/v1/songs with a lyrics file in LRC, enhanced LRC, TTML or ASS/SSA: lines, and word timing when it has any."""

import json

import pytest
from fakes import FakeStorage
from fastapi.testclient import TestClient
from test_ingest import URL, files

from shared.config import LYRICS_BUCKET
from shared.schemas.lyric_alignment import WordTimedLyrics

LRC = b"[00:02.50]la la la\n[00:06.00]hey ho\n"
ENHANCED = b"[00:01.00]<00:01.00>Paper <00:01.50>lanterns <00:02.20>\n[00:03.00]<00:03.00>home<00:04.00>\n"
TTML = b"""<tt xmlns="http://www.w3.org/ns/ttml"><body><div>
<p begin="0:01.000" end="0:03.000"><span begin="0:01.000" end="0:01.500">Paper</span>
 <span begin="0:01.500" end="0:02.500">lanterns</span></p></div></body></tt>"""
ASS = b"[Events]\nFormat: Start, End, Text\nDialogue: 0:00:01.00,0:00:03.00,{\\k50}Paper {\\k100}lanterns\n"


def stored_lines(storage: FakeStorage, song_id: str) -> list[dict[str, object]]:
    lines: list[dict[str, object]] = json.loads(storage.objects[(LYRICS_BUCKET, f"{song_id}.json")])
    return lines


def stored_words(storage: FakeStorage, song_id: str) -> WordTimedLyrics | None:
    raw = storage.objects.get((LYRICS_BUCKET, f"{song_id}.words.json"))
    return WordTimedLyrics.model_validate_json(raw) if raw is not None else None


def upload(client: TestClient, auth: dict[str, str], name: str, data: bytes) -> str:
    response = client.post(URL, files=files(lyrics=(name, data)), headers=auth)
    assert response.status_code == 201, response.text
    song_id: str = response.json()["song_id"]
    return song_id


def test_an_lrc_upload_gives_timed_lines_and_no_word_timing(
    client: TestClient, auth: dict[str, str], storage: FakeStorage
) -> None:
    song_id = upload(client, auth, "lyrics.lrc", LRC)
    assert [(i["text"], i["start"]) for i in stored_lines(storage, song_id)] == [("la la la", 2.5), ("hey ho", 6.0)]
    assert stored_words(storage, song_id) is None


@pytest.mark.parametrize(("name", "data"), [("l.lrc", ENHANCED), ("l.ttml", TTML), ("l.ass", ASS), ("l.ssa", ASS)])
def test_word_timed_files_store_their_word_timing_like_lrclibs(
    client: TestClient, auth: dict[str, str], storage: FakeStorage, name: str, data: bytes
) -> None:
    song_id = upload(client, auth, name, data)
    words = stored_words(storage, song_id)
    assert words is not None
    assert words.source == "file"
    assert [w.text for w in words.lines[0].words] == ["Paper", "lanterns"]
    assert stored_lines(storage, song_id)[0]["text"] == "Paper lanterns"


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("l.lrc", b"[ar:Nobody]\nno stamps\n"),
        ("l.ttml", b"<?xml version='1.0'?><!DOCTYPE tt [<!ENTITY a 'x'>]><tt><body><p begin='1s'>&a;</p></body></tt>"),
        ("l.ass", b"[Script Info]\nTitle: no events\n"),
        ("l.lrc", b"\xff\xfe\x00bad\x80"),
    ],
)
def test_an_unreadable_lyrics_file_is_refused_with_its_reason(
    client: TestClient, auth: dict[str, str], name: str, data: bytes
) -> None:
    response = client.post(URL, files=files(lyrics=(name, data)), headers=auth)
    assert response.status_code == 422
    assert response.json()["detail"].startswith("The lyrics could not be read: ")
