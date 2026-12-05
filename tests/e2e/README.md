# End-to-end tests

These tests drive the real stack with synthesised audio (`shared/utils/synth_clip.py`, six plucked-string notes):

* `test_pipeline.py` talks to the services directly. It uploads a clip to MinIO where the ingest endpoint would
  have put it, publishes a `split` command (`params.quality="fast"`) on `audio-commands`, and checks the events
  (PENDING, PROCESSING, COMPLETE per service, no ERROR) and the MinIO objects: both stems, the MIDI file and the
  note list. It also checks that every service image starts and answers `/health`.
* `test_ingest_api.py` goes through the public API: it uploads a song package to `POST /api/v1/songs` (and checks
  that a request without the API key is refused), waits for `/songs/{id}/status` to say `completed`, then reads
  the song and its audio back the way the player does.
* `test_mcp_http.py` reaches the MCP server the way an AI assistant does: through Caddy (the `https` profile) at
  `https://localhost:HTTPS_PORT/mcp`, into `mcp-service` (the `mcp` profile). It checks that a request without
  `KARAOKE_MCP_TOKEN` is refused, then lists the tools and calls `search_songs` with it.
  `scripts/test-changed.sh` turns both profiles on for the e2e run.

```bash
export MINIO_ROOT_USER=e2e MINIO_ROOT_PASSWORD=e2e-password MINIO_ENDPOINT=minio:9000 \
       MINIO_ACCESS_KEY=e2e MINIO_SECRET_KEY=e2e-password MINIO_BUCKET=e2e REDPANDA_BROKERS=redpanda:9092 \
       KARAOKE_API_KEY=e2e-api-key POSTGRES_PASSWORD=e2e-postgres-password
docker compose -f docker-compose.yml -f docker-compose.e2e.yml up -d --build \
    redpanda minio separation-service notes-service karaoke-app
uv run --no-project --with pytest --with httpx --with kafka-python --with minio --with numpy pytest -m e2e tests/e2e
docker compose -f docker-compose.yml -f docker-compose.e2e.yml down -v
```

Compose also starts Postgres for `karaoke-app` (hence `POSTGRES_PASSWORD`), on a throwaway volume like MinIO's. The override file builds without the GPU reservation, so this also runs on a CPU-only machine (about a minute of
separation for the clip on CPU with the `fast` model). Normal `pytest` runs skip these tests (`-m "not e2e"` in
`pytest.ini`). The first run fetches the 64 MB MDX-Net model inside `separation-service`.
The `E2E_TIMEOUT` environment variable (seconds, default 900) bounds the wait for the pipeline.
