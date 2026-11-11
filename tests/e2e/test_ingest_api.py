"""End to end through the public API: upload a song package, wait for the pipeline, read the song back.

Needs the whole compose stack including karaoke-app (see README.md). The audio is synthesised, not a recording.
"""

import json
import os
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import pytest

from shared.utils.synth_clip import OPEN_STRINGS, write_wav

pytestmark = pytest.mark.e2e

BASE = os.getenv("E2E_API_URL", "http://localhost:8000")
API_KEY = os.getenv("KARAOKE_API_KEY", "e2e-api-key")
TIMEOUT = float(os.getenv("E2E_TIMEOUT", "900"))


def _multipart(fields: dict[str, tuple[str, bytes, str]]) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    body = b""
    for name, (filename, data, content_type) in fields.items():
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'.encode()
        body += f"Content-Type: {content_type}\r\n\r\n".encode() + data + b"\r\n"
    return body + f"--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def _request(path: str, data: bytes | None = None, headers: dict[str, str] | None = None) -> tuple[int, bytes]:
    request = urllib.request.Request(f"{BASE}{path}", data=data, headers=headers or {})  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            return response.status, response.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()


def test_uploaded_song_is_processed_and_playable(tmp_path: Path) -> None:
    clip = write_wav(tmp_path / "clip.wav")
    lyrics = [{"text": f"note {i + 1}", "start": float(i), "duration": 1.0} for i in range(len(OPEN_STRINGS))]
    body, content_type = _multipart(
        {
            "manifest": (
                "manifest.json",
                json.dumps({"title": "Synthetic open strings", "quality": "fast"}).encode(),
                "application/json",
            ),
            "audio": ("clip.wav", clip.read_bytes(), "audio/wav"),
            "lyrics": ("lyrics.json", json.dumps(lyrics).encode(), "application/json"),
        }
    )

    code, _ = _request("/api/v1/songs", body, {"Content-Type": content_type})
    assert code == 401, "ingest must refuse requests without the API key"

    code, raw = _request("/api/v1/songs", body, {"Content-Type": content_type, "X-API-Key": API_KEY})
    assert code == 201, raw
    song_id = json.loads(raw)["song_id"]

    deadline = time.time() + TIMEOUT
    status: dict = {}
    while time.time() < deadline:
        code, raw = _request(f"/songs/{song_id}/status")
        assert code == 200
        status = json.loads(raw)
        assert status["status"] != "failed", status
        if status["status"] == "completed":
            break
        time.sleep(3)
    else:
        pytest.fail(f"song did not finish in {TIMEOUT:.0f}s; last status: {status}")

    code, raw = _request(f"/songs/{song_id}")
    assert code == 200
    song = json.loads(raw)
    assert song["title"] == "Synthetic open strings"
    assert isinstance(song["lyrics"], list)
    assert [item["text"] for item in song["lyrics"]] == [item["text"] for item in lyrics]
    assert song["melody_notes"], "no notes were extracted"
    assert all({"pitch", "start", "duration"} <= note.keys() for note in song["melody_notes"])

    for path in (song["audio_url"], song["vocal_audio_url"]):
        code, audio = _request(path)
        assert code == 200
        assert len(audio) > 1000
