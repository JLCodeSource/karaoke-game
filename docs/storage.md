# Storage

Everything the game keeps lives in host folders, not Docker named volumes, so `docker compose down -v` or
`docker volume prune` can never delete it.

| Setting | Default | Holds |
|---|---|---|
| `KARAOKE_DATA_DIR` | `./data` | parent of the folders below |
| `MINIO_DATA_DIR` | `$KARAOKE_DATA_DIR/minio` | audio, stems, lyrics, melody (MinIO) |
| `POSTGRES_DATA_DIR` | `$KARAOKE_DATA_DIR/postgres` | the song catalog (Postgres) |

Empty values in `.env` mean "use the default". Redpanda's topics are deliberately kept in RAM: they only carry
events, and the stored data is the source of truth.

## Recommended layout on ZFS

One dataset per folder, outside the root filesystem's dataset so a system rollback never touches song data:

```bash
sudo zfs create -o mountpoint=/srv/karaoke -o compression=lz4 -o atime=off rpool/karaoke
sudo zfs create -o recordsize=256K rpool/karaoke/minio      # audio files, read front to back
sudo zfs create -o recordsize=16K  rpool/karaoke/postgres   # database pages
sudo zfs create rpool/karaoke/backups                       # database dumps
```

Then `KARAOKE_DATA_DIR=/srv/karaoke` in `.env`, and snapshot `rpool/karaoke` recursively (for example with
sanoid). Snapshots live on the same disks: they undo mistakes but are not a backup.

## Moving existing data out of a named volume

With the stack stopped, copy the old volume into the new folder, start again, check the songs are there, and only
then remove the old volume:

```bash
docker compose stop
docker run --rm -v karaoke-game_minio-data:/from:ro -v /srv/karaoke/minio:/to alpine cp -a /from/. /to/
docker compose --env-file .env up -d
curl -s localhost:8000/api/v1/songs        # the songs should still be listed
docker volume rm karaoke-game_minio-data   # only once you are happy
```

## Song catalog

`karaoke_app` keeps one row per song in Postgres (`karaoke_app/catalog.py`): `song_id` (primary key), `source_ref`
(optional, unique), `status`, timestamps, and `doc`, a JSONB document validated by a Pydantic model. Fields that are
only displayed or stored go in `doc`, so adding one needs no migration; anything that must be filtered on or
enforced becomes a column through an Alembic migration (`karaoke_app/migrations`). The app applies pending
migrations when it starts. Without `DATABASE_URL` it runs without the catalog.

To add a migration after changing the models (with a database to compare against):

```bash
cd karaoke_app && DATABASE_URL=postgresql+asyncpg://... uv run alembic revision --autogenerate -m "what changed"
```
