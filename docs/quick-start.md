# Quick start

From a clean machine to a song you can sing. The steps were walked through on a fresh copy of the repository with a
throwaway `.env`.

## What you need

- Linux, macOS or Windows with **Docker and Docker Compose v2.24 or newer** (`docker compose version`).
- **Several GB of disk** for the images and the models the separator downloads on its first song. With an NVIDIA GPU the
  separation image is about 3 GB larger.
- **Optional: an NVIDIA GPU with the [container toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/)**
  (4 GB is enough). Without one, use the CPU setup in step 3.
- `openssl` (or any other way to make a random string) and `curl`.
- Audio you have the right to use. The game ships no music.

## 1. Get the code

```bash
git clone https://github.com/JLCodeSource/karaoke-game.git
cd karaoke-game
```

## 2. Write `.env`

```bash
cp .env.example .env
```

`.env` is ignored by git and holds every secret. Edit it and set:

| Variable | Set it to |
|---|---|
| `REDPANDA_SASL_PASSWORD` | a random string: `openssl rand -hex 24`. Use hex: the broker splits the login at the first `:`. `REDPANDA_SASL_USER` can stay `karaoke`. |
| `POSTGRES_PASSWORD` | a random string: `openssl rand -hex 24` |
| `KARAOKE_API_KEY` | a random string: `openssl rand -hex 24`. This is the key that lets you add and change songs (step 6). |
| `MINIO_ROOT_PASSWORD` and `MINIO_SECRET_KEY` | the same new password, at least 8 characters. `MINIO_ROOT_USER` and `MINIO_ACCESS_KEY` must stay equal too. |

Compose refuses to start while a required secret is empty and says which one. Everything else has a working default.
Two settings you may want:

- **`COMPOSE_SUBNET`** (default `10.201.164.0/24`): the private network the containers use. The app only believes
  `X-Forwarded-For` from this subnet, so a phone can't fake its address. Change it only if it overlaps a network you
  already use (a VPN or LAN on `10.201.164.x`); if Docker says "Pool overlaps", pick another `10.x.y.0/24` here.
- **`HOST_PORT_*`**: every published port can move, for example `HOST_PORT_API=8000`. Only the app (`8000`) and, with
  the `https` profile, Caddy (`8443` and `8088`) listen on all interfaces. Everything else, including Redpanda, MinIO
  and the console, listens on `127.0.0.1` only.

## 3. Folders, certificate and CPU-only setup

A one-shot `init` service starts before everything else. On a fresh clone it creates the data folders under `./data`,
gives the empty MinIO, Caddy and backup folders to the unprivileged user they run as (`DATA_UID:DATA_GID`, default
`10001:10001`), and makes the broker's TLS certificate (`data/redpanda-tls`). There is no `chown` and no script to run
first.

- It only touches what is **empty or missing**: a folder that already has data, and a certificate that is already there,
  are left exactly as they are, so it is safe on an existing install. Handing an existing root-owned folder over is
  still `sudo ops/migrate-data-ownership.sh` ([containers-and-network.md](security/containers-and-network.md)).
- The folders belong to `DATA_UID` afterwards, so reading them by hand needs `sudo`. To keep them yours instead, put
  your own ids in `.env` before the first start: `DATA_UID=$(id -u)` and `DATA_GID=$(id -g)`.
- Your music folder (`data/music` by default) is mounted read-only and is not touched: put songs in it as you like.
  If Docker created it, it is root's: `sudo cp` into it, or set `MUSIC_HOST_ROOT` (or the older `MUSIC_DIR`) in `.env` to a folder of yours; the "Your music" page picks folders inside it ([storage.md](storage.md#your-music-folders)).

Where the data lives, and how to move it, is in [storage.md](storage.md).

**No NVIDIA GPU?** Set `SEPARATION_ACCEL=cpu` in `.env` (a smaller image) and ask compose not to reserve a GPU, with
a file named `docker-compose.cpu.yml` next to `docker-compose.yml` (it is yours: don't commit it):

```yaml
services:
  separation-service:
    deploy: !reset null
```

Then add `-f docker-compose.yml -f docker-compose.cpu.yml` after `docker compose` in the commands below. Choose the
`fast` separation quality for songs: about real time on a laptop CPU.

## 4. Start it

```bash
docker compose up -d --build
```

The first build takes a while. Check it:

```bash
docker compose ps                 # everything "Up", postgres "healthy"
curl http://localhost:8000/health # {"status":"ok","service":"karaoke-app"}
```

Open <http://localhost:8000/> (the home page). Without any songs, <http://localhost:8000/player.html?mock=1> plays a
built-in demo tune, which is a quick way to check your browser, speakers and microphone permission.

The first song downloads the separation model into the separator's cache, so it is slow once.

## 5. Phones, and HTTPS (optional)

A browser only lets a page use the microphone or camera over HTTPS (or on `localhost`). To sing from a phone, start
Caddy too. In `.env`:

```bash
KARAOKE_HOST=<this computer's address on your network, for example the one `ip addr` shows>
KARAOKE_HTTPS=1
```

```bash
docker compose --profile https up -d
```

The game is then also at `https://<KARAOKE_HOST>:8443` (`HTTPS_PORT`), and `http://<KARAOKE_HOST>:8088`
(`HTTP_PORT`) redirects there. Phones must trust Caddy's own certificate authority once: [https.md](https.md) shows how,
and covers the other options. For a whole evening with the TV and phones, see [karaoke-night.md](karaoke-night.md).

## 6. Your API key, and your first song

`KARAOKE_API_KEY` from step 2 is the key. Anyone can open the player and sign in as a singer; only a request that
carries the key, or comes from a signed-in host, can add or reprocess songs; deleting and correcting them, and
everything else a host manages, takes a host ([security/hosts.md](security/hosts.md)). To make yourself a host, sign up,
turn on an authenticator app or a passkey on the account page, then run
`docker compose exec karaoke-app /app/.venv/bin/python -m host_cli grant <your name>` ([security/hosts.md](security/hosts.md)).

**In the browser:** open <http://localhost:8000/add.html>, paste the key (a signed-in host is not asked for it), choose an audio file (mp3, flac, wav, m4a
or ogg), give it a title and, if you have them, a `lyrics.json` ([format](../README.md#lyrics-format)), and upload. The
page shows each stage (separating, finding the notes) as it finishes. Then open the player, pick the song and sing.

**From a script:**

```bash
export KARAOKE_API_KEY=<the value from .env>
echo '{"title": "My first song", "quality": "fast"}' > manifest.json
curl -X POST http://localhost:8000/api/v1/songs \
  -H "X-API-Key: $KARAOKE_API_KEY" \
  -F "manifest=@manifest.json;type=application/json" \
  -F "audio=@song.mp3"
```

The answer is `201` with a `song_id` and `"status": "queued"`. Watch it at `GET /songs/<song_id>/status`, or list the
songs with `GET /api/v1/songs`. The fields and errors are in [api.md](api.md). To try the pipeline without your own
audio, the tests' synthesised clip is made by `python -m shared.utils.synth_clip clip.wav`.

## Stopping, updating, removing

```bash
docker compose down              # stop; your songs stay in ./data
git pull && docker compose up -d --build
```

`docker compose down -v` removes only Redpanda's throwaway queue volume and the separator's model cache; the songs and the
catalog live in the `data/` folders, which compose never deletes.

## When something fails

| You see | Cause and fix |
|---|---|
| `set REDPANDA_SASL_PASSWORD in .env` (or `POSTGRES_PASSWORD`, `MINIO_ROOT_PASSWORD`) | A required secret is empty (step 2). |
| MinIO restarts, log says `file access denied` | An existing data folder with data in it belongs to root: `sudo ops/migrate-data-ownership.sh` (step 3). A fresh folder is handled by the `init` service. |
| Uploads answer `401` | The key you sent isn't `KARAOKE_API_KEY`; or `503`: it is empty. |
| `could not select device driver "nvidia"` | No GPU runtime: use the CPU setup in step 3. |
| `Pool overlaps with other one on this address space` | Set another `COMPOSE_SUBNET` (step 2). |
| The phone can't use the microphone | It needs HTTPS: step 5. |
