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
git clone https://github.com/karaoke-knight/karaoke-knight.git
cd karaoke-knight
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
| `MUSIC_HOST_ROOT` | optional: a folder other than `~/Music` that holds your music. Leave it empty and `~/Music` is mounted at `/music`; you pick folders inside it in step 6, and your files are never changed unless an administrator allows renaming. |
| `KARAOKE_API_KEY` | a random string: `openssl rand -hex 24`. The key for scripts and the API, which add and change songs without a signed-in host (step 6). |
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
- Your music needs no setting: your `~/Music` folder is mounted and is never changed unless an administrator allows renaming. Open the first-run
  guide (or the "Your music" page) and pick the folders in it that hold songs ([storage.md](storage.md#your-music-folders)).
  If `~/Music` does not exist, run `mkdir -p ~/Music` before the first start (otherwise Docker creates it empty and
  owned by root, which does no harm, but you would need `sudo` to put songs in it). To look somewhere other than
  `~/Music`, set `MUSIC_HOST_ROOT` in `.env`.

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

## 6. Your host account, your music and your first song

Open <http://localhost:8000/>. On a fresh install the library shows **Get started**, which opens a guide
(<http://localhost:8000/welcome.html>) that knows where you are from the server, so you can leave and come back:

1. **Create the first host.** A host manages the game: the music folders, adding songs, deleting and correcting them.
   Make yourself the **administrator**, who is a host and also manages the accounts. Sign up on the [account page](http://localhost:8000/account.html), turn on an authenticator app or a passkey, then
   make that account an administrator on this computer:

   ```bash
   docker compose exec karaoke-app /app/.venv/bin/python -m host_cli promote-admin <your name>
   ```

   ([security/admins.md](security/admins.md), [security/hosts.md](security/hosts.md); `host_cli grant <name>` makes a
   plain host). Sign in with the authenticator code. To have new sign-ups wait for your approval, set `SIGN_UP=approval`
   in `.env`.
2. **Point at your music.** The guide shows the folders inside your `~/Music`; add one (or the whole folder) and it is
   scanned in the background. To look somewhere other than `~/Music`, set `MUSIC_HOST_ROOT` in `.env` and restart (`docker compose up -d`).
3. **Choose songs.** In the library tick the songs you want and press **Add selected to the game**: each is separated, its
   notes are found, and it is ready to sing. Lyrics and covers are found where they are missing ([storage.md](storage.md#your-music-folders)).
4. **Sing.** In the library press **Sing now** beside a song, then **Enable microphone** and **Play**. For an evening with
   several singers press **Add to queue** instead: the night's queue sits beside the list, and **Start the first turn**
   begins it.

**Uploading a file, for scripts and the API.** `KARAOKE_API_KEY` from step 2 is for scripts and the API only: no page asks
for it or keeps it. Anyone can open the player and sign in as a singer; only a signed-in host (in the browser) or a script
that sends the key can add or reprocess songs. In the browser, sign in as a host, then <http://localhost:8000/add.html>
takes an audio file (mp3, flac, wav, m4a or ogg), a title and, if you have one, a `lyrics.json` ([format](../README.md#lyrics-format)).
Without a host session the page says "Sign in as a host to add a song".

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
| Uploads answer `401` | In the browser: sign in as a host. From a script: the key you sent isn't `KARAOKE_API_KEY`; or `503`: it is empty. |
| The guide says it cannot see a music folder | Create `~/Music` (or set `MUSIC_HOST_ROOT` in `.env` to your music folder) and restart the game (step 6). |
| `could not select device driver "nvidia"` | No GPU runtime: use the CPU setup in step 3. |
| `Pool overlaps with other one on this address space` | Set another `COMPOSE_SUBNET` (step 2). |
| The phone can't use the microphone | It needs HTTPS: step 5. |
