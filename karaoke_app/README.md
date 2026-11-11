# karaoke_app

The HTTP API of the game (FastAPI). It accepts song packages, stores everything in MinIO, queues the processing
pipeline through Redpanda, tracks per-stage progress, and serves the data the player needs. It also serves the
static player from `frontend/`.

| Route | Purpose |
|---|---|
| `POST /api/v1/songs` | Ingest a song package (multipart, `X-API-Key` header). See `docs/api.md`. |
| `GET /api/v1/songs` | List songs with their status |
| `GET /songs/{id}/status` | Per-stage progress: `upload`, `separation`, `melody`, `lyrics` |
| `GET /songs/{id}` | Lyrics, melody notes and audio urls for the player (409 while still processing) |
| `GET /data/{lyrics,melody,accompaniment,vocals}/{id}` | The raw objects; audio supports HTTP Range |
| `GET /health`, `/ready`, `/status`, `/metrics` | Service probes |

Configuration (environment): `KARAOKE_API_KEY` (required to enable ingest), `MAX_UPLOAD_MB` (default 100),
`CORS_ORIGINS`, `FRONTEND_DIR`, `MINIO_*`, `REDPANDA_BROKERS`, and `MINIO_<NAME>_BUCKET` / `AUDIO_COMMAND_TOPIC`
overrides (defaults in `shared/config.py`).

Run the tests (unit tests use in-memory fakes; the `tests/shared` ones need MinIO and Redpanda, see the Makefile):

```bash
make test-karaoke_app
```
