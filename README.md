# Karaoke

An open-source karaoke game you run yourself. Bring your own audio: the game separates the vocals from the
backing track, works out the melody, and lets you sing along against a piano roll and timed lyrics while it scores
your pitch through the microphone.

![The player showing the piano roll and lyrics](docs/img/player-mock.png)

## How it works

```
 song package ──> karaoke_app ──> Redpanda ──> separation_service ──> notes_service ──> karaoke_app ──> player
 (audio, lyrics)  POST /api/v1/songs   split      vocals + backing        notes (SwiftF0)      /songs/{id}    piano roll,
                  stores in MinIO,                 (audio-separator)                                          lyrics, scoring
                  catalog row in Postgres
```

| Part | What it does |
|---|---|
| `karaoke_app` | FastAPI: ingests song packages, tracks progress, serves the data and the static player; also the shared singing queue, player accounts, scores, recordings and the phone link |
| `separation_service` | Separates vocals and accompaniment with [audio-separator](https://github.com/nomadkaraoke/python-audio-separator) (the only GPU user) |
| `notes_service` | Turns the vocal stem into notes with SwiftF0 and a note segmenter (CPU) |
| `frontend/` | Player (piano roll, lyrics, microphone scoring, latency calibration) and the song entry page |
| `shared/` | Schemas, Redpanda and MinIO clients, topic and bucket names, the test-clip synthesiser |
| `mcp_service/` | Optional MCP server, so an AI assistant can browse songs and the queue ([connecting one](mcp_service/README.md#quick-start)) |
| Postgres, MinIO, Redpanda | Postgres holds the song catalog, queue, players and scores; MinIO the audio, stems, lyrics and notes; Redpanda carries the commands and events ([data model](docs/data-model.md)) |

Start here: [quick start](docs/quick-start.md). Details: [architecture](docs/architecture.md), [API](docs/api.md), [data model](docs/data-model.md), [storage](docs/storage.md),
[lyric alignment](docs/lyric-alignment.md), [HTTPS for phones](docs/https.md), [testing](docs/testing.md),
[note pipeline benchmarks](docs/pitch-pipelines.md), [batch runner](docs/batch-runner.md),
[security notes](docs/security/), [maintainers](docs/maintainers.md).

## Quick start

You need Docker with Compose v2.24 or newer (and an NVIDIA GPU with the container toolkit for fast separation; without
one, see the CPU setup in the [quick-start guide](docs/quick-start.md#3-give-the-data-folders-an-owner)). The
full walk-through, with what each setting does and what to do when a step fails, is in
[docs/quick-start.md](docs/quick-start.md). In short:

```bash
git clone https://github.com/karaoke-knight/karaoke-knight.git && cd karaoke-knight
cp .env.example .env
# edit .env: set REDPANDA_SASL_PASSWORD, POSTGRES_PASSWORD, KARAOKE_API_KEY (each: openssl rand -hex 24)
# and a MinIO password (MINIO_ROOT_PASSWORD and MINIO_SECRET_KEY, the same, 8+ characters)
mkdir -p data/minio data/backups data/caddy data/postgres   # MinIO, Caddy and the backup run as DATA_UID:DATA_GID
sed -i '/^DATA_UID=$/d;/^DATA_GID=$/d' .env                            # run them as you (or leave the default and see the guide)
printf 'DATA_UID=%s\nDATA_GID=%s\n' "$(id -u)" "$(id -g)" >> .env
docker compose up -d --build
```

Open <http://localhost:8000/>: a fresh install shows **Get started**, a four-step guide. It leads you to make the first
host (sign up, turn on an authenticator app, then one command on the server), point the game at your music (it lists the
folders in your `~/Music` and scans the ones you pick; `MUSIC_HOST_ROOT` in `.env` looks elsewhere), choose songs in the library with **Add selected to the
game**, and test the microphone in the player. Without a backend, <http://localhost:8000/player.html?mock=1> plays a
built-in demo tune. The pages never ask for `KARAOKE_API_KEY`: a signed-in host does everything there. The key is for
scripts and the API only ([uploading a file](docs/quick-start.md#6-your-host-account-your-music-and-your-first-song),
`POST /api/v1/songs`).

To make yourself the administrator (a host who also manages the accounts), sign up on the account page, turn on an
authenticator app or a passkey, then run:

```bash
docker compose exec karaoke-app /app/.venv/bin/python -m host_cli promote-admin <your name>
```

With `SIGN_UP=approval` in `.env`, new accounts wait until you approve them on the Admin page
([docs/security/admins.md](docs/security/admins.md)).

Phones need HTTPS for the microphone: `docker compose --profile https up -d` adds Caddy ([docs/https.md](docs/https.md)).
The compose network uses `COMPOSE_SUBNET` (default `10.201.164.0/24`); change it in `.env` if it clashes with yours.

### Run a whole evening

Open `tv.html` on the TV and `remote.html` on phones: a full-screen TV that plays the queue, and a phone remote to
add, skip and reorder turns. See [docs/karaoke-night.md](docs/karaoke-night.md).

### Bring your own audio

The game ships no music. You give it files (mp3, flac, wav, m4a or ogg) through the
entry page or `POST /api/v1/songs` (see [docs/api.md](docs/api.md)). Optional extras: `lyrics.json` with timed
text, and ready-made vocal and accompaniment stems, which skip the separation. Use only audio you are allowed to
use. The model weights the separator fetches on first use have their own licences.

### Lyrics format

`lyrics.json` is a list of timed items, one per word or one per line:

```json
[{"text": "la la la", "start": 12.5, "duration": 2.0}, {"text": "ta da ta", "start": 14.5, "duration": 2.0}]
```

## Development

Python 3.13 (3.11 for the two audio services), [uv](https://docs.astral.sh/uv/), and Docker (the tests start MinIO,
Redpanda and Postgres in containers). Run `pre-commit install` once: it sets up the formatter, linters, type checks and
the commit-message check, and a pre-push hook that runs `scripts/test-changed.sh`.

```bash
make help            # all targets
make check           # while working: lint, game server types, fast unit tests on fakes
make lint            # ruff, same version as CI
make test-karaoke_app test-separation_service test-notes_service
make test-frontend   # Node 24 (types in the tests are stripped by Node itself); or in a container, below
```

The service tests that need MinIO, Redpanda or Postgres start them in Docker themselves (once per run, with their own
buckets, topics and rows per test; see [testing](docs/testing.md)); without Docker they are skipped. Before pushing, run
`pre-commit run --all-files && TEST_EVERYTHING=1 scripts/test-changed.sh`, or `scripts/push.sh`, which does the checks and
the push.

```bash
docker run --rm -v "$PWD/frontend":/app -w /app node:24-bookworm bash -c "npm ci && npm test"
```

The end-to-end tests (`make e2e`, see [tests/e2e](tests/e2e/README.md)) run the whole pipeline on a synthesised
clip. Test audio is always generated by `shared/utils/synth_clip.py`; no recordings are committed.

Work is tracked with [beads](https://github.com/steveyegge/beads) (settings in `.beads/`); see [CONTRIBUTING.md](CONTRIBUTING.md) and [AGENTS.md](AGENTS.md).

## Security

Report a vulnerability privately through GitHub: see [SECURITY.md](SECURITY.md). How the game is hardened is in [docs/security/](docs/security/).


## Licence

AGPL-3.0, see [LICENSE](LICENSE). Third-party files and their licences: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
