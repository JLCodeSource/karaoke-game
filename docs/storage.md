# Storage

Everything the game keeps lives in host folders, not Docker named volumes, so `docker compose down -v` or
`docker volume prune` can never delete it.

| Setting | Default | Holds |
|---|---|---|
| `KARAOKE_DATA_DIR` | `./data` | parent of the folders below |
| `MINIO_DATA_DIR` | `$KARAOKE_DATA_DIR/minio` | audio, stems, lyrics, melody, recordings, pitch traces (MinIO) |
| `POSTGRES_DATA_DIR` | `$KARAOKE_DATA_DIR/postgres` | the song catalog, singing queue, players and scores (Postgres) |
| `BACKUP_DATA_DIR` | `$KARAOKE_DATA_DIR/backups` | nightly dumps of the Postgres database |
| `MUSIC_DIR` | `$KARAOKE_DATA_DIR/music` | your own music, mounted **read-only** for the "Your music" page |
| `CADDY_DATA_DIR` | `$KARAOKE_DATA_DIR/caddy` | Caddy's certificates and certificate authority (only with the `https` profile, [https.md](https.md)) |

What is in MinIO and what is in Postgres is listed in [data-model.md](data-model.md). Recordings (`karaoke-recordings` bucket, private, one object pair per take) live in the same MinIO. For a ZFS host give
them their own dataset (`rpool/karaoke/recordings`) and point `MINIO_DATA_DIR` at a parent that holds it, or run a second
MinIO there; deleting a take through the API removes its objects.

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
(optional, unique), `status`, timestamps, and `doc`, a JSONB document validated by a Pydantic model. The same database
holds the singing queue, players and their sign-ins, and scores (tables in [data-model.md](data-model.md)). Fields that are
only displayed or stored go in `doc`, so adding one needs no migration; anything that must be filtered on or
enforced becomes a column through an Alembic migration (`karaoke_app/migrations`). The app applies pending
migrations when it starts. Without `DATABASE_URL` it runs without the catalog.

To add a migration after changing the models (with a database to compare against):

```bash
cd karaoke_app && DATABASE_URL=postgresql+asyncpg://... uv run alembic revision --autogenerate -m "what changed"
```

## Database backups

The `postgres-backup` service writes `catalog-<time>.dump` (pg_dump custom format, the whole database) to `BACKUP_DATA_DIR` every day
at `BACKUP_HOUR` (UTC) and deletes dumps older than `BACKUP_KEEP_DAYS`. A dump survives Postgres upgrades where the
raw data folder may not. Snapshots of the data folders and these dumps still live on the same disks: copy them
somewhere else for a real backup.

Take one now, or restore one into a fresh database:

```bash
docker compose run --rm postgres-backup now
docker compose exec postgres createdb -U karaoke karaoke_restored
docker compose exec -T postgres pg_restore -U karaoke -d karaoke_restored < data/backups/catalog-<time>.dump
```

To replace the live database with a dump instead, stop `karaoke-app`, `dropdb` and `createdb` `karaoke`, restore into
it, and start `karaoke-app` again.

## Integrity

Objects written with `put_bytes` carry their SHA-256 (`x-amz-checksum-sha256`): MinIO refuses an upload whose body
does not match, and keeps the checksum with the object. The catalog records the SHA-256 and size of every original
(and of uploaded stems) as well, independently of MinIO. To re-read every recorded file and compare:

```bash
docker compose exec karaoke-app uv run python verify.py   # exit status 1 if anything is missing or changed
```
