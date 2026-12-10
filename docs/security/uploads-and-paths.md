# Uploads and file paths: audit

Bead `karaoke-security-uploads-and-paths`, part of the security sweep (`karaoke-security-sweep`).
Goal: hostile uploads and file names can't exhaust the server, escape their folders or crash the audio pipeline.
Every limit below has a test, mostly in `karaoke_app/tests/test_security_uploads.py`.

## Entry points

| Entry point | What comes in | Limits now | Tested by |
| --- | --- | --- | --- |
| `POST /api/v1/songs` (API key) | `manifest`, `audio`, optional `lyrics`, `vocals`, `accompaniment` parts and a `source_ref` form field | manifest 64 KiB; lyrics 1 MiB; each audio part `MAX_UPLOAD_MB` (default 100); audio up to 30 minutes by its header; extension in `mp3 flac wav m4a ogg`; stems `mp3`; `source_ref` matches `SOURCE_REF_PATTERN` | `test_security_uploads.py` (size, content, length), `test_ingest.py` |
| `PUT /api/v1/songs/{id}/melody` (API key) | JSON `{notes}` | at most 20,000 notes; pitch 0-127, start at least 0, duration up to 30 s | `test_security_uploads.py`, `test_melody_edits.py` |
| `PUT /api/v1/songs/{id}/lyric-lines` (host) | JSON `{lines}` | at most 2,000 lines; 1-300 characters after trimming, start at least 0, duration above 0 and up to 60 s | `test_lyric_edits.py` |
| `GET /api/v1/music`, `/music/art`, `/music/found-art`, `POST /music/enrich`, `POST /music/import` | a file path inside the music folder (`MUSIC_ROOT`), a search text; an import takes 1 to 50 paths and reads each file whole | path 1-1000 characters; an imported file gets the upload's own checks (extension, `MAX_UPLOAD_MB`, content is the type it claims, 30 minutes), and its cover is kept only if it is a PNG, JPEG or WebP of at most 10 MiB; search 200; listing at most 2,000 files out of 20,000 scanned; `.lrc` sidecar at most 1 MiB; cover image at most 10 MiB | `test_security_uploads.py`, `test_music_api.py`, `test_music_scan.py`, `test_music_import.py` |
| Song id in every route that takes one (`/songs/{id}`, `/data/...`, `/api/v1/songs/{id}/...`) | a path segment | must be a whole lower-case UUID | `test_security_uploads.py` |
| `/data/stems/{id}/{option}/{stem}`, `?option=` | option and stem names | option must be a registry name or `supplied`; stem must be one that option keeps | `test_security_uploads.py` |
| Separation worker (`separation_service`) | a `source_key` and quality in a broker command | audio longer than 30 minutes refused before a model loads; unreadable audio fails the job with its reason | `test_separation_engine.py` |
| Notes worker (`notes_service`) | the vocal stem named in a broker command | malformed audio raises within seconds and uploads nothing | `test_malformed_audio.py` |

Not covered here, because other beads own them: recordings and pitch traces upload (`karaoke-security-recordings-and-traces-privacy`),
outbound fetches (`karaoke-security-outbound-fetches`), and which routes need a key or a player (`karaoke-security-api-auth`).

## What was found and what changed

| # | Finding | Fix |
| --- | --- | --- |
| 1 | The audio file name was the only check of its type: any bytes called `tune.mp3` were stored and queued. | Header parsed with mutagen; wrong or unreadable content is 415 before anything is stored. Stems too. A 30,000-case fuzz of mutated and truncated WAV/MP3 raised nothing but a refusal. |
| 2 | Manifest and lyrics shared the 100 MB audio cap. | Own caps: 64 KiB and 1 MiB (413). |
| 3 | A 2 KB WAV could declare four hours; a 44 KB FLAC holds half an hour of silence. Both were queued. | API refuses audio whose header declares over 30 minutes (413); the separator refuses it too, before loading a model. |
| 4 | The scanner read any `.lrc` sidecar or cover image whole, whatever its size. | Larger than 1 MiB / 10 MiB is treated as absent. |
| 5 | A `.lrc` sidecar or `cover.*` that is a symlink out of `MUSIC_ROOT` was read and served (`/music/art` returned the target image). | Both must resolve inside the music folder. |
| 6 | A NUL byte in a music path raised an unhandled `ValueError`. | Treated as outside the folder (400). |
| 7 | `SONG_ID_PATTERN.match` lets `$` match before a final newline: `/data/lyrics/<uuid>%0a` answered 200 after looking up a key containing a newline. | `fullmatch` in `_song_id`. |

## Held already (pinned by tests that passed on arrival)

- Song ids with `..`, encoded slashes, absolute paths, backslashes, NUL, upper case or 5,000 characters reach no object key: the tests record every key the storage is asked about.
- Upload file names are used only for their extension; every stored key is `<uuid>.<ext>` or `<uuid>_<option>_<part>.mp3`.
- Music paths with `..`, an absolute path or encoded separators are 400 on art and enrich; audio files and folders that are symlinks out of the music folder are neither listed nor served.
- Audio cut short after a complete header is accepted and read as far as it goes (the decoders clamp to the bytes present); audio cut inside its header, junk and empty files fail fast in the notes worker and in the separator's loader.

## Limits that still need work (beads)

- `karaoke-security-upload-body-limit` (P1): the multipart parser spools every part to temp files before the route's caps run, so a hostile client can still fill the disk. Needs a total-body cap in `main.py` and at Caddy.
- `karaoke-security-upload-caps-settings` (P2): the new caps are module constants; move them into `settings.py` and share the 30-minute figure.
- `karaoke-security-song-id-anchor` (P2): the shared `StoredSong` validator still uses `.match`.
- `karaoke-security-ascii-ids` (P2): pitch trace and recording ids are checked with `isalnum()`, which accepts non-ASCII.

## Not done, and why

- MP3 length comes from the file size unless there is a Xing header, so a hostile Xing header can lie; the separator's own 30-minute check (on the decoded length) is the backstop.
- A real separation of a corrupt file was not run: the engine tests mock the separator, and loading a model needs the GPU. Probes with the loaders (soundfile, librosa) showed junk and empty files fail in under 0.1 s; a 30-byte truncated WAV took 6 s in librosa's fallback decoder before failing, and the API refuses it first.
- Songs uploaded before these checks are not re-checked.

## Request body caps (`karaoke-security-upload-body-limit`)

Starlette's multipart parser writes every file part to a temp file (spooled to disk past 1 MiB) before the route runs, so the per-part caps in `api.py` only fired after a hostile client had already filled the disk. `karaoke_app/body_limit.py` is an ASGI middleware (registered in `main.py`, inside CORS) that caps the whole request body first:

- A declared `Content-Length` over the cap is refused with 413 without reading a byte: the route and the parser never run, and no temp file is opened.
- A chunked body, or one that under-declares its length, is counted as it arrives. The first chunk that takes the total past the cap is answered with 413 and the app is shown a client that hung up, so the parser stops. The middleware sends the 413 itself because FastAPI turns an exception raised from `receive()` into a 400.
- Bytes up to the cap are still read, so an oversize chunked upload can spool at most the cap to disk before it is cut off, and Starlette deletes the temp files when the parser stops. Only a declared oversize body is refused with nothing written at all; Caddy's `request_body max_size` (same figures) stops both before the app is reached.

| Route | Cap | Why |
| --- | --- | --- |
| `POST /api/v1/songs` | 3 × `MAX_UPLOAD_MB` + 2 MiB + `MAX_COVER_BYTES` (default 312 MiB) | Three audio parts (original, vocals, accompaniment) at `MAX_UPLOAD_MB` each, plus the manifest (64 KiB cap) and lyrics (1 MiB cap), rounded up to 2 MiB for multipart framing, and the optional cover (`MAX_COVER_BYTES`, 10 MiB). |
| `POST /api/v1/recordings` | `MAX_UPLOAD_MB` (default 100 MiB) | The take is the raw body, and the store refuses more than `MAX_UPLOAD_MB` itself. |
| `POST /api/v1/queue/{id}/recording` | `MAX_UPLOAD_MB` (default 100 MiB) | A turn's video from the host's TV: the raw body, under the same store cap. |
| `POST /api/v1/debug/pitch-traces` | `PITCH_TRACE_MAX_BYTES` | Same figure the route enforces. |
| `PUT /api/v1/songs/{id}/melody` | 4 MiB | `MelodyEdit` allows 20,000 notes; at about 100 bytes of JSON a note that is 2 MiB. |
| Everything else | 1 MiB | Small JSON bodies. |

The 2 MiB, 4 MiB and 1 MiB figures are constants in `body_limit.py`, not settings. A request exactly at the cap is accepted; one byte over is refused. Tests: `karaoke_app/tests/test_body_limit.py`.
