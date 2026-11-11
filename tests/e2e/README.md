# End-to-end tests

Drives the real stack (Redpanda, MinIO, `spleeter_service`, `basicpitch_service`) with a synthesised clip (`shared/utils/synth_clip.py`):

1. uploads the clip to MinIO where the ingest endpoint would have put it,
2. publishes a `split` command (`params.quality="fast"`) on `audio-commands`,
3. `spleeter_service` separates it, uploads vocals and accompaniment and emits `separated-events`, then publishes `extract_melody`,
4. `basicpitch_service` extracts the melody, uploads a MIDI and a JSON file and emits `melody-events`.

The test asserts the events (PENDING, PROCESSING, COMPLETE per service, no ERROR) and the MinIO objects.

```bash
export MINIO_ROOT_USER=e2e MINIO_ROOT_PASSWORD=e2e-password MINIO_ENDPOINT=minio:9000 \
       MINIO_ACCESS_KEY=e2e MINIO_SECRET_KEY=e2e-password MINIO_BUCKET=e2e REDPANDA_BROKERS=redpanda:9092
docker compose -f docker-compose.yml -f docker-compose.e2e.yml up -d --build \
    redpanda minio spleeter-service basicpitch-service
uv run --no-project --with pytest --with kafka-python --with minio --with numpy pytest -m e2e tests/e2e
docker compose -f docker-compose.yml -f docker-compose.e2e.yml down -v
```

The override file builds without the GPU reservation, so this also runs on a CPU-only machine (about a minute of
separation for the clip on CPU with the `fast` model). Normal `pytest` runs skip these tests (`-m "not e2e"` in
`pytest.ini`). The first run fetches the 64 MB MDX-Net model inside `spleeter-service`.
The `E2E_TIMEOUT` environment variable (seconds, default 900) bounds the wait for the pipeline.
