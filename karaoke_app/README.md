# karaoke_app

The HTTP API of the game (FastAPI). It accepts song packages, stores the files in MinIO and a catalog row in Postgres,
queues the processing pipeline through Redpanda, tracks per-stage progress, and serves the data the player needs. It also
serves the static player from `frontend/`, and keeps the shared singing queue, player accounts, scores and recordings.

| Route | Purpose |
|---|---|
| `POST /api/v1/songs` | Ingest a song package (multipart, `X-API-Key` header). See `docs/api.md`. |
| `GET /api/v1/songs` | List songs with their status (filters and paging with the catalog) |
| `GET /songs/{id}/status` | Per-stage progress: `upload`, `separation`, `melody`, `lyrics` |
| `GET /songs/{id}` | Lyrics, melody notes and audio urls for the player (409 while still processing) |
| `GET /data/{lyrics,melody,accompaniment,vocals}/{id}` | The raw objects; audio supports HTTP Range |
| `/api/v1/songs/{id}/...` | Reprocess, stems, melody corrections, lyric alignment, LRCLIB lookups, lyric offset (API key) |
| `/api/v1/queue` | The shared singing queue and its event stream |
| `/api/v1/players`, `/sessions`, `/me/...`, `/passkeys/...` | Accounts: password, authenticator app, passkeys |
| `/api/v1/performances`, `/guest-performances`, `/songs/{id}/leaderboard` | Scores |
| `/api/v1/recordings` | Singers' takes |
| `/api/v1/music/...` | Your music folder |
| `/api/v1/phone/rooms` | The phone as microphone and camera (WebSocket signalling) |
| `/api/v1/debug/pitch-traces` | Pitch debug traces |
| `GET /health`, `/ready`, `/status`, `/metrics` | Service probes |

`docs/api.md` describes every route. `docs/data-model.md` describes the Postgres tables and the MinIO objects.

Configuration (environment): `KARAOKE_API_KEY` (required to enable ingest), `DATABASE_URL` (Postgres; without it the
catalog, queue, accounts and scores are off), `MAX_UPLOAD_MB` (default 100), `CORS_ORIGINS`, `FRONTEND_DIR`,
`SIGN_UP` (`open` or `approval`), `MUSIC_ROOT`, `MUSIC_AUTO_ADD`, `ENRICH_ONLINE`, `ENRICH_USER_AGENT`, `KARAOKE_HOST`, `KARAOKE_HTTPS`, `HTTPS_PORT`, `PITCH_TRACE_MAX_BYTES`,
`MINIO_*`, `REDPANDA_BROKERS`, and `MINIO_<NAME>_BUCKET` / `AUDIO_COMMAND_TOPIC` / `LYRICS_EVENT_TOPIC` overrides (defaults in
`shared/config.py`). Startup chores can be switched off with `KARAOKE_DISABLE_BACKFILL=1`, `KARAOKE_DISABLE_REQUEUE=1`
and `KARAOKE_DISABLE_TRACKER=1`. Pending Alembic migrations (`migrations/`) run when the app starts.

Run the tests (unit tests use in-memory fakes; the integration tests start MinIO, Redpanda and Postgres in Docker, see
`docs/testing.md`):

```bash
make unit-karaoke_app    # fast, no servers
make test-karaoke_app    # everything
```
