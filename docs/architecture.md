# Architecture

The game is a small set of services joined by Redpanda (Kafka API) for commands and events and by MinIO (S3 API)
for files. Nothing talks to another service directly except through those two. `karaoke_app` alone also uses Postgres
for the song catalog, the singing queue, player accounts and scores; the audio services never touch it. What lives in
which store is in [data-model.md](data-model.md).

```mermaid
sequenceDiagram
    participant C as Client (entry page or script)
    participant A as karaoke_app
    participant M as MinIO
    participant P as Postgres
    participant R as Redpanda
    participant S as separation_service
    participant N as notes_service
    C->>A: POST /api/v1/songs (manifest, audio, lyrics?, stems?)
    A->>M: audio, manifest, lyrics (karaoke-source, karaoke-lyrics)
    A->>P: song row (status queued, file hashes)
    A->>R: split on audio-commands
    A-->>C: 201 {song_id, status_url}
    R->>S: split
    S->>M: read audio, write vocals and accompaniment stems
    S->>R: separated-events (pending, processing, complete)
    S->>R: extract_melody on audio-commands
    R->>N: extract_melody
    N->>M: read vocals, write notes (.json) and MIDI
    N->>R: melody-events (pending, processing, complete)
    R->>A: events (status tracker records stage state in MinIO and the song's status in Postgres)
    C->>A: GET /songs/{id}/status ... then GET /songs/{id}
```

If the package already contains both stems, `karaoke_app` skips separation and publishes `extract_melody` itself.

## Services

| Service | Stack | Consumes | Produces | GPU |
|---|---|---|---|---|
| `karaoke_app` | FastAPI, SQLAlchemy and asyncpg (Postgres), kafka-python, minio | `separated-events`, `melody-events` | `audio-commands`, `lyrics-events` | no |
| `separation_service` | audio-separator (ONNX / PyTorch), FastAPI health endpoints | `audio-commands` (`split`) | `separated-events`, `audio-commands` (`extract_melody`) | yes (`FORCE_CPU_MODE=true` to disable) |
| `notes_service` | SwiftF0 (ONNX), numpy, mido | `audio-commands` (`extract_melody`) | `melody-events` | no |

Both audio services keep the names of the engines they started with; see their READMEs.

Messages are wrapped as `{"content": "<json>", "timestamp": ..., "client_id": ...}` by `shared/utils/redpanda.py`.
Commands and events are Pydantic models in `shared/schemas/`; names of topics and buckets live in `shared/config.py`.

## Topics

| Topic | Message |
|---|---|
| `audio-commands` | `AudioProcessingCommand`: `split` (params `source_key`, `quality`) or `extract_melody` |
| `separated-events` | `SeparatedEvent`: `pending`, `processing`, `complete`, `error` |
| `melody-events` | `MelodyEvent`: same states, plus the MIDI and JSON keys when complete |
| `lyrics-events` | `LyricsEvent`: emitted when a package with lyrics is accepted |

## GPU budget

The reference machine has a 4 GB RTX A1000. Only the separator reserves it (`docker-compose.yml`), and Compose
builds its image with the CUDA runtime (`SEPARATION_ACCEL=gpu`, the default; `cpu` builds the small CPU image that CI
uses). Measured on that card with a 60 s excerpt of a real song (2026-11-21):

| Model | Settings | Time | Speed | Peak GPU |
|---|---|---|---|---|
| fast (MDX-Net, ONNX) | | 28 s | 2.1x real time | 2.4 GB |
| high (BS-RoFormer) | overlap 8, fp32 (audio-separator's default) | 756 s | 0.08x | 3.0 GB |
| high | overlap 4, fp16 | 295 s | 0.20x | |
| high | overlap 2, fp32 | 400 s | 0.15x | |
| high | **overlap 2, fp16 (the default now)** | 163 s | 0.37x | |

Listen test, 23 Nov (4 songs, blind, 1-5, vocals / backing; the GPU alone, 60 s excerpts): Kim Mel-Band (`melband`,
11 s, 3.2 GB peak) 4.25 / 4.0; BS-RoFormer ep_317 at overlap 8 fp32 4.25 / 4.0 (313 s); `high` (ep_317, overlap 2,
fp16, 25 s, 2.5 GB) 4.0 / 4.0; ep_368 (`bsr368`, 33 s) 4.0 / 4.0; htdemucs_ft (28 s, 1.4 GB) 3.75 / 3.75; Spleeter
(CPU) 3.5 / 3.0; `fast` 2.75 / 2.5. So Spleeter is not cleaner than the RoFormers, overlap 8 fp32 buys about 0.25 for
twelve times the time, and `fast` is the weak one. All of `fast`, `high`, `melband`, `bsr368`, `htdemucs_ft` (its drums, bass and other stems are mixed into the accompaniment) and `stems6` (htdemucs_6s: the same, with guitar and piano, and each of the five stems is kept as a file of its own for a stem mixer) are offered for now.

So a four-minute song takes about two minutes with `fast` and about eleven with `high`. `SEPARATION_OVERLAP` and
`SEPARATION_HALF_PRECISION` (auto, true, false) change the high model's settings; more overlap is a little
smoother and much slower. The blind listening test that chose the high model used the old overlap of 8; the
quality at overlap 2 with fp16 has not been listened to yet. SwiftF0 is a 132 KiB model and is faster than real time on the CPU
(`docs/pitch-pipelines.md`), so the notes service has no GPU reservation and a plain Python base image. The browser
finds the singer's pitch in an AudioWorklet on the CPU, which also needs no GPU.

### Several options per song

An import from the music folder runs every option named in `IMPORT_SEPARATION_OPTIONS` (default `fast`, `melband`,
`high`, `bsr368`), fastest first by each option's benchmarked rate. The fastest is the song's first run: its stems
become the active ones and its vocals make the notes, so the song is playable as soon as it finishes. The others are
queued at the same time as later runs (`params.later` on the SPLIT command). A later run stores its option's stems
beside the first's, makes no notes, and leaves the song's status alone; `GET /songs/{id}/status` shows each
option's state under `options`, and the player can switch to any option that is complete.

The separation service runs one separation at a time (one model fits the 4 GB card). Its run order (`run_order.py`)
always starts a waiting first run before any waiting later run, so a new import is never queued behind another
song's later options, and waiting later runs don't hold the service's `MAX_CONCURRENT_SEPARATIONS` slots. A later
run that has already started is not stopped, so a first run that arrives then waits for it: at most one option's
run (about 30 s per minute of audio for `high` or `bsr368`).

Uploads are not affected: an upload runs the one option its manifest names.

## The player

`frontend/` is TypeScript (strict, no `any`) compiled by `tsc` to ES modules next to the sources, served by `karaoke_app` (the Docker image builds them). The audio element is the clock.

* `sync.js`, `roll.js`, `lyrics-view.js`, `transport.js`: lyrics timing, piano roll geometry and drawing.
* `backdrop.js`: the optional parallax scenes behind the notes (the player's Background picker, saved per browser).
  - Each scene is a few layers of plain rectangles, made once per stage size from a seeded generator. They are drawn on
    the roll's own canvas, between its background and its grid, so a scene adds rect fills but no repaint area.
    Measured in Chromium at 800×260: about 0.11 ms a frame for the plain roll, and 0.12–0.30 ms more with a scene.
  - Each layer moves left with song time, slower than the notes (far layers slowest). Pausing, seeking and changing
    the speed move the scene with the song; there is no tempo in a song's data, so time is the beat it keeps.
  - The colours are the `--scene-*` tokens: dim, with at least 3:1 contrast for the notes (a test checks it). The
    lyrics are a separate panel, so a scene never sits behind them. With `prefers-reduced-motion` the scene holds still.
* `motion.js`: how much the player moves. The system's `prefers-reduced-motion`, and the player's own **Low motion**
  box (saved per browser), for a remote desktop or a slow screen share, where every redrawn frame is sent again.
  - Either one stills the scene and turns off the hit effects. Low motion also has `transport.js` publish a frame at
    most every 125 ms (`LOW_MOTION_FRAME_MS`), so the roll moves in fewer, larger steps. A seek, pause or end still
    shows at once, and scoring is unaffected: pitch samples come from the microphone, not the frame loop.
  - Measured in headless Chromium over 5 s of playback (mock song, 1280×800), plain roll: 60 redraws a second, about
    1,150 canvas calls and 5.8 ms of frame work a second. With Low motion: 7.4 redraws, 142 canvas calls and 1.7 ms.
    With Low motion off, the figures match the player before the setting existed.
  - The frame loop writes the time and score text only when it changes (`setText` in `dom.js`).
  - The pitch worklet costs about 0.03 ms per 128-sample block on average (p99 0.10 ms), against the 2.67 ms the
    block lasts, so pitch detection is not where the frame time goes.
* `mic.js` and `services/pitch-worklet.js`: the microphone (echo cancellation and noise suppression are off
  because they distort pitch) feeds an AudioWorklet that low-passes and decimates to about 16 kHz, keeps a 32 ms ring
  buffer and runs the McLeod pitch method every 10 ms; its clarity and a loudness floor are the voicing gate. Only
  `{hz, clarity, rms}` messages reach the main thread. `player.html?debug` shows them, for tuning the gate on real
  singing. Design and measurements: `prototypes/wasm-pitch/README.md`.
* `score.js`: the scorer. `calibration.js`: latency estimate from taps. (`pitch.js` and `services/frame-capture.js`,
  the earlier main-thread YIN path, are kept as the baseline for the prototype's comparison page.)
* `ingest.js`, `entry.js`: the entry page (upload with progress, status polling).
* The rest of the player talks to the game server: `queue.js` (the shared singing queue), `account.js` and
  `performances.js` (sign-in, scores), `recordings.js`, `library.js` and `music.js` (song list, your music folder),
  `phone.js` and `phone-box.js` (the phone as microphone and camera over WebRTC, [api.md](api.md)), `melody-edit.js`
  (correcting notes) and `pitch-trace.js` (the `?debug=pitch` capture, [testing.md](testing.md)). Pages: `index.html` (the home page: the song library, catalog songs and your music folders together; each ready song can be sung or queued, the night's queue sits beside it with who sings, fair rotation and Start/Next turn, and a panel manages the music folders), `add.html` (upload a song),
  `player.html`, `melody.html`, `music.html`, `lab.html` (blind A/B listening lab), `account.html` and `phone.html`.

Scoring: each pitch sample counts for the time since the previous one (at most 0.1 s). It is a hit when it is
within one semitone of the note being sung; octaves are forgiven by default, because singers pick the octave that
suits their voice. A note's coverage is its hit time over its duration (perfect from 85%, good 60%, ok 35%); the
score is hit time over the time elapsed so far, from 0 to 100. Calibration shifts samples by the measured delay.

## Testing layers

1. Unit tests per service with in-memory fakes where possible; anything that talks to MinIO, Redpanda or Postgres is
   also tested on the real server. `shared/testing/servers.py` starts each server in Docker once per run (or reuses
   the one a `TEST_*` variable names), and each test gets its own buckets, topics and rows ([testing.md](testing.md)).
2. Frontend unit tests (`node --test`) for every pure module.
3. `tests/e2e`: the real stack on a synthesised clip, CPU only.
