# Storage

Everything the game keeps lives in host folders, not Docker named volumes, so `docker compose down -v` or
`docker volume prune` can never delete it.

| Setting | Default | Holds |
|---|---|---|
| `KARAOKE_DATA_DIR` | `./data` | parent of the folders below |
| `MINIO_DATA_DIR` | `$KARAOKE_DATA_DIR/minio` | audio, stems, lyrics, melody, recordings, pitch traces (MinIO) |
| `POSTGRES_DATA_DIR` | `$KARAOKE_DATA_DIR/postgres` | the song catalog, singing queue, players and scores (Postgres) |
| `BACKUP_DATA_DIR` | `$KARAOKE_DATA_DIR/backups` | nightly dumps of the Postgres database |
| `MUSIC_HOST_ROOT` | `$MUSIC_DIR`, else `~/Music` | override only: the one host folder the library can see, mounted **read-write** (the app writes nothing until renaming is allowed, below) at `/music`; see [Your music folders](#your-music-folders) |
| `MUSIC_READ_ONLY` | blank | `true` keeps the music folder mounted read-only, whatever the Admin page says; `false` allows renaming from the first run. Blank: an administrator decides on the Admin page, see [Renaming files (optional)](#renaming-files-optional) |
| `MUSIC_DIR` | `~/Music` | the older name for the same setting; it still works when `MUSIC_HOST_ROOT` is empty |
| `CADDY_DATA_DIR` | `$KARAOKE_DATA_DIR/caddy` | Caddy's certificates and certificate authority (only with the `https` profile, [https.md](https.md)) |

What is in MinIO and what is in Postgres is listed in [data-model.md](data-model.md). Recordings (`karaoke-recordings` bucket, private, one object pair per take) live in the same MinIO. For a ZFS host give
them their own dataset (`rpool/karaoke/recordings`) and point `MINIO_DATA_DIR` at a parent that holds it, or run a second
MinIO there; deleting a take through the API removes its objects.

Empty values in `.env` mean "use the default". Redpanda's topics are deliberately kept in RAM: they only carry
events, and the stored data is the source of truth.

## Your music folders

The "Your music" page keeps a list of folders, and each is scanned for songs. The containers can only see what is
mounted, so compose mounts **one** host folder, the music root, at `/music` inside the app. The page's
"Add folder" browses subfolders of that root, and only those can be added.

- **No setting needed.** Your `~/Music` folder is mounted by default; pick the folders that hold songs in the first-run
  guide or the "Your music" page. Nothing is scanned until you add a folder. If `~/Music` is missing, `make up`
  creates it for you (as you, not root). A bare `docker compose up` starts too: Docker creates the folder, empty and
  owned by root, so you would need `sudo` to put songs in it. Run `mkdir -p ~/Music` first to keep it yours.
- **A `MUSIC_DIR` you already set keeps working** as the mount. It was scanned and registered when the database was
  upgraded to 0.3.0; a new install picks its folders in the app.
- **To reach somewhere else**, set `MUSIC_HOST_ROOT` in `.env` and restart: your home folder
  (`MUSIC_HOST_ROOT=/home/you`), a mounted drive (`MUSIC_HOST_ROOT=/mnt/music`), or a whole disk. Then pick the folders
  that hold music in the page.
- **Read-only by default.** The mount is `:ro` and the app does not write into it: scanning, importing and the lyric
  lookups only read. The one exception is the opt-in below. A symlink that points outside the root is not followed, and a path with `..` or an absolute path is refused.
- **Permissions:** the app runs as an unprivileged user (10001), so it can read only what that user can: give it read
  access (`chmod -R o+rX` on the music, or a group) rather than running anything as root.
- Removing a folder from the list forgets its index only. Songs already imported stay in the game.

### Renaming files (optional)

Some files carry names like `Track 01` or `Unknown Artist`. The library's **Name unknown** filter lists them, and a host
can ask for candidate names (from the folder's cue sheets, playlists and other files, and with an AcoustID key (the Admin page, or `ACOUSTID_KEY`) from the
sound itself) and press **Use this**. That keeps the chosen title and artist **in the game's database only**: your files
are not touched.

A host can also tick **Also rename the file**. That is the one thing in the game that writes to your music folder, so it
is off until you turn it on, and it needs a read-write mount:

1. An administrator ticks **Allow renaming music files** under Settings on the Admin page. Until then the option is hidden in the library, with a note saying why. (`MUSIC_READ_ONLY=false` in `.env` only sets how this starts, before anyone has chosen.)
2. The app's user must be able to write in the folders (the group or ACL that gives it read access can give write access too).

What a rename does, and does not do:

- It renames the file **inside its own folder** to `Artist - Title` with the same extension, after removing characters
  some file systems refuse. It never moves a file, and **never overwrites**: if that name is taken, nothing changes.
- **Other apps will see the new name** (your music player, a sync tool, a backup). A `.lrc` lyrics file beside the song
  keeps its old name, so rename it too, or its lyrics will no longer pair with the song.
- Every rename (old and new name, who did it) goes into the host audit log, and the library offers **Undo rename**
  for as long as the old name is free.
- Untick the switch to stop renaming. `MUSIC_READ_ONLY=true` in `.env` goes further: it mounts the folder read-only, so nothing can write there, and the Admin page says so.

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
