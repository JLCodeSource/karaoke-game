# Data model

The game keeps its data in three places:

| Where | Holds | Source of truth for |
|---|---|---|
| **Postgres** (`karaoke_app/catalog.py` and friends, migrations in `karaoke_app/migrations`) | one row per song, the shared singing queue, players and their sign-ins, scores | what songs exist and their state, who the players are, who sang what |
| **MinIO** (buckets named in `shared/config.py`) | the audio and everything derived from it, singers' takes, pitch traces | the bytes: originals, stems, lyrics, notes, recordings |
| **Redpanda** | commands and events between services | nothing: topics are transient (see [architecture.md](architecture.md)) |

Postgres is optional for the song pipeline. Without `DATABASE_URL` the app still ingests, processes and plays songs from
MinIO alone (the list is built by reading every manifest, and filters, lyric offset, the lyrics backfill and
`POST /api/v1/reprocess` are off), but the queue, player accounts and scores answer `503`. The app applies pending
Alembic migrations when it starts.

## Postgres

Every table is created by a migration in `karaoke_app/migrations/versions/` (0001 to 0005) and mapped by the SQLAlchemy
classes named below. Ids are UUIDs, times are `timestamptz`.

### `songs` (`catalog.Song`, migration 0001)

| Column | Type | Notes |
|---|---|---|
| `song_id` | UUID, primary key | the same id that names the song's objects in MinIO |
| `source_ref` | text, unique, nullable | where the song came from (`POST /api/v1/songs` form field); a second upload with the same value is answered with the first song |
| `status` | varchar(16), indexed | `queued`, `processing`, `completed` or `failed`; the status tracker updates it from the stage events |
| `created_at`, `updated_at` | timestamptz | defaults to now; `updated_at` changes on every update |
| `doc` | JSONB | the flexible part, validated as `catalog.SongDoc`; unknown fields are kept |

Indexes: `ix_songs_status`; a GIN `jsonb_path_ops` index on `doc`; trigram GIN indexes on `lower(doc->>'title')` and
`lower(doc->>'artist')` (extension `pg_trgm`) for the substring search of `GET /api/v1/songs?q=`.

`doc` fields (`SongDoc`):

| Field | Meaning |
|---|---|
| `title` (required), `artist`, `language`, `duration`, `notes` | copied from the manifest at ingest |
| `has_lyrics` | the song has stored lyrics (supplied at ingest, or found by the LRCLIB lookup) |
| `has_cover` | the song has cover art, stored as `{id}.cover` in `karaoke-source` (set when a song is imported from the music folder) |
| `files` | `{role: {key, sha256, size}}` for `source` (the original audio) and, when stems were uploaded, `vocals` and `accompaniment`; `karaoke_app/verify.py` re-reads them and compares the hashes |
| `processing` | `{stage: version}` the song was queued with (`separation`, `melody`), compared with `SEPARATION_VERSION` and `MELODY_VERSION` in `shared/config.py` to find songs made by an older model |
| `lyric_offset` | seconds added to every lyric time (`PUT /api/v1/songs/{id}/lyric-offset`) |
| `difficulty` | the star rating and the facts behind it (`karaoke_app/difficulty.py`), set once the melody is known |
| `lyrics_lookup` (extra field) | what the last LRCLIB lookup found: `{status: found/already_has/not_found/plain_only, reason, at, source}` (`karaoke_app/lyrics_fetch.py`) |

A field that is only shown or stored lives in `doc`, so adding one needs no migration. Something that must be
filtered on or kept unique becomes a column.

### `queue_entries` (`singing_queue.QueueEntry`, migrations 0002, 0009 and 0010)

The shared singing queue: one row per turn.

| Column | Notes |
|---|---|
| `entry_id` | UUID, primary key |
| `song_id` | foreign key to `songs`, `ON DELETE CASCADE`, indexed |
| `singers` | JSONB list of names (empty: open to anyone) |
| `position` | float; waiting turns play in this order, moving a turn swaps positions |
| `status` | `waiting`, `singing` or `done`, indexed |
| `created_at` | |
| `player_id` | foreign key to `players`, `ON DELETE SET NULL`, nullable (0009): the player who queued the turn signed in with their own name among its singers, so their result goes to their account |
| `scored_at` | nullable (0009): when the turn's result was saved |
| `added_by` | who queued it, up to 80 characters, nullable (0010): `guest:` and a hash of the browser's `karaoke_guest` cookie; only that browser or a host may move or remove the turn. Empty for turns queued before 0010 |

### `players`, `credentials`, `player_sessions` (`players.py`, migration 0003)

- `players`: `player_id` (primary key), `name` (up to 24 characters), `name_key` (the case-folded name, **unique**),
  `created_at`, `is_host` (0007), and from 0014 `is_admin`, `approved`, `disabled`, `must_change_password` and
  `last_sign_in_at` ([security/admins.md](security/admins.md)).
- `credentials`: `credential_id` (primary key), `player_id` (foreign key, cascade), `kind`, `secret`, `created_at`;
  index on `(player_id, kind)`. `kind` is `password` (`secret` is an Argon2id hash), `totp` or `totp-pending`
  (an authenticator app's secret, in use or not yet confirmed) or `passkey` (`secret` is JSON
  `{id, public_key, sign_count}`, base64url).
- `player_sessions`: `token_hash` (primary key: the SHA-256 of the `karaoke_session` cookie; the token itself is never
  stored), `player_id` (foreign key, cascade, indexed), `created_at`, `expires_at` (30 days after sign-in).

### `performances` (`performances.Performance`, migrations 0004 and 0005)

A score for a song. Columns: `performance_id` (primary key), `player_id` (foreign key to `players`, cascade, **nullable**),
`guest_name` (up to 24 characters) and `claim_hash` (the SHA-256 of a claim token, indexed) for a guest's score,
`song_id` (foreign key to `songs`, cascade), `score` (integer 0 to 100), `details` (JSONB: grade counts, longest
streak, key and speed, per-line percentages; it can grow without a migration) and `created_at`.
Indexes: `(song_id, score)` for the leaderboard, `(player_id, created_at)` for a player's history.

A guest's score has no `player_id` until the guest signs in and claims it with the token (`POST /api/v1/me/claim`).
A song's board shows each player's best score.

Deleting a song deletes its queue entries and scores through the foreign keys. Deleting a player deletes their
credentials, sessions and scores.

## MinIO

Objects are keyed by the song's UUID (`{id}`). Names come from `shared/config.py`; `karaoke_app/store.py` is the code that
reads and writes them.

| Bucket | Object | Written by | Content |
|---|---|---|---|
| `karaoke-source` | `{id}.{mp3,flac,wav,m4a,ogg}` | ingest | the uploaded audio |
| `karaoke-source` | `{id}.manifest.json` | ingest | `StoredSong`: manifest, audio key, `has_lyrics`, `has_stems`, `active_option` (the separation option whose stems play), `created_at` |
| `karaoke-source` | `{id}.cover` | music import | the cover art: PNG, JPEG or WebP, its type read from the bytes |
| `karaoke-source` | `{id}.status.json` | status tracker | `{"stages": {"separation": "processing"}, "error": null}` |
| `karaoke-lyrics` | `{id}.json` | ingest, or the LRCLIB lookup | list of `{text, start, duration}` |
| `karaoke-lyrics` | `{id}.plain.json` | LRCLIB lookup | untimed lines, when LRCLIB had only plain lyrics |
| `karaoke-lyrics` | `{id}.aligned.json` | align-lyrics | lines aligned to the vocal stem, with word times; dropped by a reprocess |
| `karaoke-lyrics` | `{id}.words.json` | lrclib-words | LRCLIB's word timing; kept by a reprocess |
| `karaoke-vocals` | `{id}_{option}_vocals.mp3` | separator (`supplied` for stems sent at ingest) | isolated vocals, one object per separation option that was run |
| `karaoke-accompaniment` | `{id}_{option}_accompaniment.mp3` | separator (`supplied` for stems sent at ingest) | backing track, likewise |
| `karaoke-melody` | `{id}.json`, `{id}.mid` | notes service | notes `[{pitch, start, duration}]` and a type-1 MIDI file at 120 bpm |
| `karaoke-melody` | `{id}.edited.json` | `PUT /api/v1/songs/{id}/melody` | the corrected notes; the extracted ones stay |
| `karaoke-recordings` | `{player_id}.{recording_id}.media`, `.json` | `POST /api/v1/recordings` | a singer's take, and its info (`RecordingInfo`); private, only its owner can read it |
| `karaoke-pitch-traces` | `{trace_id}.trace.json`, `.info.json` | `POST /api/v1/debug/pitch-traces` | a pitch debug trace; private, read back with the API key |

The manifest object is written last, so a song exists for the API only once everything else is stored. With the
catalog, the song is then added as a row (`status` `queued`). The objects are the source of truth for "done"
(`GET /songs/{id}/status` checks for them); the status object only adds what objects cannot say, such as "running" and
failure messages, and the tracker copies the resulting overall status to `songs.status`.

A song keeps the stems of every option it was separated with, and the manifest's `active_option` says which one plays
(`GET /api/v1/songs/{id}/stems` lists them, `PUT /api/v1/songs/{id}/stems/active` chooses). A reprocess with one
option replaces only that option's stems. Stems made before options were kept have the plain keys
(`{id}_vocals.mp3`) and no `active_option`; a reprocess replaces them.

Stored lyrics are always a list. Documents written in the older `{"lyrics": [...], "metadata": {...}}` shape are
normalised when read (`shared/schemas/song_package.py`, `normalize_lyrics`).

## Postgres or MinIO: where does a new piece of data go?

- Small, structured, queried or filtered, or tied to a player: Postgres (a `doc` field if it is only displayed, a
  column or table if it is filtered, joined or must be unique).
- Bytes, or documents read whole and keyed by the song: MinIO.
- The song catalog holds the file keys and SHA-256 hashes of the originals, so the two stores can be checked against
  each other.

Songs stored before the catalog existed are copied into it when the app starts (`karaoke_app/backfill.py`,
`KARAOKE_DISABLE_BACKFILL=1` turns it off), from their manifests.

Redpanda topics are described in [architecture.md](architecture.md). Redpanda runs on tmpfs in the compose file, so
topics are transient; the MinIO and Postgres data are in host folders ([storage.md](storage.md)).
