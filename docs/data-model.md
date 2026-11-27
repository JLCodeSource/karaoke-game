# Data model

There is no relational database: everything is an object in MinIO, keyed by the song's UUID (`{id}`), plus
messages in Redpanda. Names come from `shared/config.py`.

| Bucket | Object | Written by | Content |
|---|---|---|---|
| `karaoke-source` | `{id}.{mp3,flac,wav,m4a,ogg}` | ingest | the uploaded audio |
| `karaoke-source` | `{id}.manifest.json` | ingest | `StoredSong`: manifest, audio key, `has_lyrics`, `has_stems`, `active_option` (the separation option whose stems play), `created_at` |
| `karaoke-source` | `{id}.status.json` | status tracker | `{"stages": {"separation": "processing"}, "error": null}` |
| `karaoke-lyrics` | `{id}.json` | ingest | list of `{text, start, duration}` |
| `karaoke-lyrics` | `{id}.aligned.json` | align-lyrics | lines aligned to the vocal stem, with word times |
| `karaoke-vocals` | `{id}_{option}_vocals.mp3` | separator (`supplied` for stems sent at ingest) | isolated vocals, one object per separation option that was run |
| `karaoke-accompaniment` | `{id}_{option}_accompaniment.mp3` | separator (`supplied` for stems sent at ingest) | backing track, likewise |
| `karaoke-melody` | `{id}.json`, `{id}.mid` | notes service | notes `[{pitch, start, duration}]` and a type-1 MIDI file at 120 bpm |

The manifest object is written last, so a song exists for the API only once everything else is stored. The objects
are the source of truth for "done" (`GET /songs/{id}/status` checks for them); the status object only adds what
objects cannot say, such as "running" and failure messages.

A song keeps the stems of every option it was separated with, and the manifest's `active_option` says which one plays
(`GET /api/v1/songs/{id}/stems` lists them, `PUT /api/v1/songs/{id}/stems/active` chooses). A reprocess with one
option replaces only that option's stems. Stems made before options were kept have the plain keys
(`{id}_vocals.mp3`) and no `active_option`; a reprocess replaces them.

Stored lyrics are always a list. Documents written in the older `{"lyrics": [...], "metadata": {...}}` shape are
normalised when read (`shared/schemas/song_package.py`, `normalize_lyrics`).

Redpanda topics are described in [architecture.md](architecture.md). Redpanda runs on tmpfs in the compose file, so
topics are transient; MinIO data is in the `minio-data` volume.
