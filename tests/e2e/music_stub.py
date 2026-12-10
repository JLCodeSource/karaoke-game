"""
The outside world of the browser e2e's "Your music" spec (frontend/e2e/specs/your-music.spec.mjs), in one container.

On start it writes a music folder of synthesised tracks into MUSIC_DIR (never a recording: AGENTS.md, "Test data"), then
answers https on port 443 as LRCLIB, MusicBrainz and the Cover Art Archive with the certificate in TLS_DIR
(tests/e2e/lookup_tls.sh). The e2e compose network gives this container those three names and karaoke-app trusts only
this stack's CA (SSL_CERT_FILE), so the app's online lookups come here and never reach the internet. The folder:

    Ready/E2E Synth - One Note Ready.wav    a timed .lrc beside it and a cover.png in its folder: nothing to look up
    Lookups/E2E Lookup - Found Online.wav   nothing; the lookups find timed lyrics and a cover
    Lookups/E2E Lookup - Nothing Online.wav nothing; the lookups find nothing either
    Unnamed/Track 01.wav                    a placeholder name; mix.m3u beside it names it "E2E Unnamed - Picked Name"
    not-audio.wav                           text named .wav, which the folder's scan skips
    Escape.wav                              a link out of the folder, which the scan skips too

Each track is one pitch sung eight times from 1 s, like the harness's oneNote() (frontend/e2e/harness/wav.mjs), so a
microphone holding that pitch sings it in tune. The tracks differ in length, so each is its own song (the import
names a song by its file's SHA-256).
"""

import json
import math
import os
import ssl
import struct
import sys
import wave
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

RATE = 16000
PITCH = 62  # the harness's ONE_PITCH
NOTES = [(1 + i * 0.6, 0.5) for i in range(8)]  # (start, duration) in seconds
FOUND_SECONDS = 7.5  # the length of "Found Online", which the lookups' answers match
READY = ".stub-ready"  # the compose healthcheck looks for it in the folder
RELEASE = "e2e00000-0000-4000-8000-000000000001"  # the release whose cover the Cover Art Archive answers with


def sung(seconds: float) -> bytes:
    """16-bit mono samples of NOTES at PITCH, as a voice-like tone (a fundamental and two overtones)."""
    hz = 440 * 2 ** ((PITCH - 69) / 12)
    samples = []
    for i in range(int(seconds * RATE)):
        t = i / RATE
        value = 0.0
        for start, duration in NOTES:
            if start <= t < start + duration:
                edge = min(1.0, (t - start) / 0.02, (start + duration - t) / 0.02)  # no clicks
                w = 2 * math.pi * hz * t
                value = edge * 0.4 * (math.sin(w) + 0.4 * math.sin(2 * w) + 0.2 * math.sin(3 * w))
        samples.append(round(max(-1.0, min(1.0, value)) * 32767))
    return struct.pack(f"<{len(samples)}h", *samples)


def write_wav(path: Path, seconds: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(sung(seconds))


def png(rgb: tuple[int, int, int], size: int = 64) -> bytes:
    """A square PNG of one colour."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = b"".join(b"\0" + bytes(rgb) * size for _ in range(size))
    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def lrc() -> str:
    return "".join(f"[00:{start:05.2f}]la{i + 1}\n" for i, (start, _) in enumerate(NOTES))


def write_folder(root: Path) -> None:
    write_wav(root / "Ready" / "E2E Synth - One Note Ready.wav", 7.0)
    (root / "Ready" / "E2E Synth - One Note Ready.lrc").write_text(lrc())
    (root / "Ready" / "cover.png").write_bytes(png((40, 120, 200)))
    write_wav(root / "Lookups" / "E2E Lookup - Found Online.wav", FOUND_SECONDS)
    write_wav(root / "Lookups" / "E2E Lookup - Nothing Online.wav", 6.5)
    write_wav(root / "Unnamed" / "Track 01.wav", 5.5)
    (root / "Unnamed" / "mix.m3u").write_text("#EXTM3U\n#EXTINF:5,E2E Unnamed - Picked Name\nTrack 01.wav\n")
    (root / "not-audio.wav").write_text("this is not audio\n")
    escape = root / "Escape.wav"
    if not escape.is_symlink():
        escape.symlink_to("/etc/hostname")


def lrclib(query: dict[str, list[str]]) -> list[dict[str, object]]:
    """LRCLIB's /api/search: one timed record for "Found Online", none for anything else."""
    if query.get("track_name") != ["Found Online"]:
        return []
    return [
        {
            "id": 1,
            "trackName": "Found Online",
            "artistName": "E2E Lookup",
            "duration": FOUND_SECONDS,
            "plainLyrics": "".join(f"la{i + 1}\n" for i in range(len(NOTES))),
            "syncedLyrics": lrc(),
        }
    ]


def musicbrainz(query: dict[str, list[str]]) -> dict[str, object]:
    """MusicBrainz's recording search: one sure match, on RELEASE, for "Found Online"; none for anything else."""
    if '"Found Online"' not in query.get("query", [""])[0]:
        return {"recordings": []}
    return {"recordings": [{"score": 100, "length": int(FOUND_SECONDS * 1000), "releases": [{"id": RELEASE, "title": "E2E"}]}]}


class Lookups(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        url = urlsplit(self.path)
        host = (self.headers.get("Host") or "").split(":")[0]
        query = parse_qs(url.query)
        if host == "lrclib.net" and url.path == "/api/search":
            self.answer(200, "application/json", json.dumps(lrclib(query)).encode())
        elif host == "musicbrainz.org" and url.path == "/ws/2/recording":
            self.answer(200, "application/json", json.dumps(musicbrainz(query)).encode())
        elif host == "coverartarchive.org" and url.path == f"/release/{RELEASE}/front-250":
            self.answer(200, "image/png", png((200, 80, 40)))
        else:
            self.answer(404, "text/plain", b"not found\n")

    def answer(self, status: int, kind: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    music, tls = Path(os.environ["MUSIC_DIR"]), Path(os.environ["TLS_DIR"])
    ready = music / READY  # a dot file, which the folder's scan skips
    ready.unlink(missing_ok=True)
    write_folder(music)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tls / "stub.pem", tls / "stub.key")
    server = ThreadingHTTPServer(("0.0.0.0", 443), Lookups)  # noqa: S104 - the stack's private network only
    server.socket = context.wrap_socket(server.socket, server_side=True)
    ready.touch()  # the healthcheck: the folder is written and the server listens
    print("music stub: folder written, answering on 443", file=sys.stderr, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
