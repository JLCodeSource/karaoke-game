# Data model

There is no relational database: everything is an object in MinIO, keyed by the song's UUID (`{id}`), plus
messages in Redpanda. Names come from `shared/config.py`.

| Bucket | Object | Written by | Content |
|---|---|---|---|
| `karaoke-source` | `{id}.{mp3,flac,wav,m4a,ogg}` | ingest | the uploaded audio |
| `karaoke-source` | `{id}.manifest.json` | ingest | `StoredSong`: manifest, audio key, `has_lyrics`, `has_stems`, `created_at` |
| `karaoke-source` | `{id}.status.json` | status tracker | `{"stages": {"separation": "processing"}, "error": null}` |
| `karaoke-lyrics` | `{id}.json` | ingest | list of `{text, start, duration}` |
| `karaoke-lyrics` | `{id}.aligned.json` | align-lyrics | lines aligned to the vocal stem, with word times |
| `karaoke-vocals` | `{id}_vocals.mp3` | separator (or ingest with stems) | isolated vocals |
| `karaoke-accompaniment` | `{id}_accompaniment.mp3` | separator (or ingest with stems) | backing track |
| `karaoke-melody` | `{id}.json`, `{id}.mid` | notes service | notes `[{pitch, start, duration}]` and a type-1 MIDI file at 120 bpm |

The manifest object is written last, so a song exists for the API only once everything else is stored. The objects
are the source of truth for "done" (`GET /songs/{id}/status` checks for them); the status object only adds what
objects cannot say, such as "running" and failure messages.

Stored lyrics are always a list. Documents written in the older `{"lyrics": [...], "metadata": {...}}` shape are
normalised when read (`shared/schemas/song_package.py`, `normalize_lyrics`).

Redpanda topics are described in [architecture.md](architecture.md). Redpanda runs on tmpfs in the compose file, so
topics are transient; MinIO data is in the `minio-data` volume.
