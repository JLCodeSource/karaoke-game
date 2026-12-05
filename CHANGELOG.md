# Release notes

## Unreleased

### Redeploy notes: the API key now opens only the scripts' routes

Bead `karaoke-security-api-key-scope`. `KARAOKE_API_KEY` used to open every managing route. It now opens only the routes
the scripts call:

* `POST /api/v1/songs` (ingest, the batch runner, curl)
* `POST /api/v1/songs/{id}/reprocess` and `POST /api/v1/reprocess`
* `PUT /api/v1/songs/{id}/stems/active` (the batch runner)
* `POST /api/v1/music/import` (the MCP server)

A signed-in host ([docs/security/hosts.md](docs/security/hosts.md)) still opens those, and is now the only way into
the rest: deleting a song, note and lyric corrections, word timing, the lyrics and cover backfills, the debug pitch
traces, and granting or revoking hosts. A request with only the key gets `401` there.

Before you redeploy:

* **Make a host first** if you have none: sign up, turn on an authenticator app or a passkey, then run
  `docker compose exec karaoke-app /app/.venv/bin/python -m host_cli grant <name>`. `POST /api/v1/hosts` with the key
  no longer works.
* **Scripts of your own** that send the key to any other route stop working; do that from a host's browser instead.
  The batch runner and the MCP server need no change.
* **The pages** already use a host's session instead of the key. Someone who is not a host can still paste the key to
  upload, but no longer to correct notes or get word timing.

## 0.1.0

First public version.

* Ingest API for song packages (`POST /api/v1/songs`) with API-key authentication; UUID song ids.
* Separation with audio-separator (`high` and `fast` presets) and notes with SwiftF0; only the separator uses the GPU.
* Player with piano roll, timed lyrics, microphone input, live scoring, latency calibration and a results screen.
* Song entry page with upload progress and per-stage status.
* Synthesised test audio; end-to-end tests through the services and through the API.
