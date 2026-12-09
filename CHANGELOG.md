# Release notes

## Unreleased

### Music needs no setting

* Your `~/Music` folder is mounted read-only at `/music` by default, and the first-run guide and the "Your music" page
  pick folders inside it: no `.env` value is needed. `MUSIC_HOST_ROOT` (or the older `MUSIC_DIR`) only points the mount
  somewhere else. **If your songs lived in `data/music` and you set neither, set `MUSIC_DIR=./data/music`** (or move
  them). If `~/Music` does not exist, run `mkdir -p ~/Music` first; Docker would make it empty and root-owned.
* Compose no longer registers the mounted folder by itself: nothing is scanned until a host picks folders in the app
  (`MUSIC_AUTO_ADD=1` in `.env` brings the old behaviour back).

### A guided first run

* A fresh install now opens on a **Get started** guide (`welcome.html`, pointed to from the library): create the first host,
  point the game at your music under `MUSIC_HOST_ROOT`, choose songs, test the microphone. What it shows comes from the
  server (`GET /api/v1/first-run`: three booleans), so an install that already has a host and folders never sees it.
* **No API key in the browser.** The add, library, music, notes and player pages no longer have a field for
  `KARAOKE_API_KEY`, keep it in the browser or send it: a signed-in host does every page action on their session, and a
  page that needs a host says "Sign in as a host to ..." with a link to the account page. The key stays a server setting
  for scripts and the API.
* The quick start now leads with `MUSIC_HOST_ROOT` and the host account. Uploading with `KARAOKE_API_KEY` stays, for scripts and the API.

### Redeploy: TLS on Redpanda's HTTP APIs

* The schema registry, HTTP proxy and admin API of Redpanda now speak HTTPS only, with the certificate you already have
  from `ops/redpanda-tls.sh` (nothing to regenerate). **If your `.env` sets `SCHEMA_REGISTRY_URL`, change it to
  `https://redpanda:8081`** (or delete the line: the default is right). `docker compose up -d` recreates the broker and the
  services; Redpanda's data is a tmpfs, so as on every recreation topics and anything queued are lost.
* Tools of yours on `localhost` ports 18081 (registry), 18082 (proxy) and 19644 (admin) now need `https://`,
  `--cacert ./data/redpanda-tls/ca.pem` and the login. The ports are unchanged and still `127.0.0.1` only.

## 0.2.0 (2026-12-05)

A karaoke night is now something you run from the TV, with phones as microphones, hosts who manage it and a scoreboard.
On the way to making the repository public, every route, container and connection went through a security sweep.
**Read "Redeploy from 0.1.0" below before you upgrade**: the stack won't start without a new `.env` value, and the
API key loses most of its powers.

### Hosts and accounts

* A **host role** on player accounts. A host is a player who signed in with an authenticator code or a passkey and was
  granted the role, from the command line or by another host. Each host action goes into an audit log
  (docs/security/hosts.md).
* The pages use the host's session instead of the API key. The queue has guest and host rules: a guest manages only
  their own turns.
* The API key opens only the scripts' routes (see the note below).
* A host can correct a song's lyric lines (words and start times) on a new lyrics page, linked from the notes page. The
  original lyrics are kept, so a correction can be reverted.
* Authenticator codes and passkey removal limit failed attempts.

### Phone rooms and the phone page

* One phone room per TV night. The TV releases the last singer's phone for the next singer.
* The phone and remote pages are one-handed and mobile first.
* A dropped phone rejoins its room by itself once the network is back.
* Room limits:
  * a quota per address, and a resume secret for taking a phone over
  * limits on frames and messages, and settings for each
  * when the server is full, the stalest room is evicted first, and connected rooms last
* The join QR code scales, keeps its size, and stays on the TV's screen.
* A host, or the API key, can list the open rooms (never their tokens).

### TV and player

* The TV:
  * night and song scoreboards
  * saves each turn's score under its singers, but only when a host has signed in on that TV
  * a layout you can read from the sofa
  * the remote code stays on screen during a song
* One design system:
  * shared tokens and components on every page
  * a home page and a shared header
  * links between a song's pages
  * a 404 page
* The player has a clearer visual hierarchy while you sing, and parallax scenes behind the notes.
* A **Low motion** setting, with lighter frames for remote desktops.
* A content security policy on every page, `style-src 'self'` included.
* Feedback, empty and error states:
  * an empty library says so
  * a failed song offers Try again, and Remove for hosts
  * the add page follows the whole job
* Accessibility work toward WCAG 2.2 AA.

### Video recordings and sharing

* A recordings page to list, play and delete your own takes.
* Share a recording by a private link, with a cap on views per address.
* A turn's video belongs to the singer's account, not the TV's.
* Deleting a recording revokes its share links, and deleting an account revokes all of the player's links.

### Separation options and the lab

* A song can carry several separation options. They run fastest first, so the song is playable at once and the better
  stems arrive when time allows.
* `IMPORT_SEPARATION_OPTIONS` chooses the options for imported songs.
* The listening lab compares them.

### Music folder import

* The "Find missing" lookups (LRCLIB, MusicBrainz and the Cover Art Archive) follow no redirects.
* The import passes the new upload caps and separation options through.

### MCP server

* A new MCP server for AI assistants:
  * read-only tools, and resources for the catalog, the queue, lyrics and notes
  * action tools behind scopes (`queue`, `admin`)
  * `list_phone_rooms`
* It runs as an optional compose service on HTTP (the `mcp` profile, behind Caddy), with a bearer token.
* mcp_service/README.md has the quick start.

### Security hardening

* **Redpanda:**
  * a SASL/SCRAM login, and TLS on the Kafka API from a private CA
  * logins on the schema registry, the HTTP proxy and the admin API
* **Containers:**
  * the images the project builds drop every capability and run with a read-only root
  * MinIO, Caddy and the backup run as an unprivileged user (`DATA_UID:DATA_GID`)
  * third-party images are pinned by digest
* **Network:**
  * the broker, console, MinIO and health ports listen on `127.0.0.1` only
  * the compose network has a fixed subnet, and `X-Forwarded-For` is trusted only from it
* **Uploads:** caps you can set in `.env`, and the cover counts towards the body cap.
* **Errors and logs:**
  * error bodies use fixed messages
  * logs leave out tokens, paths and dumps
  * `/health` reports less
* **Supply chain:**
  * dependency and image audits
  * static and secret scans in CI
  * Node on the LTS image
  * filelock 4.3.3, for the moderate advisory where ReadWriteLock could remove unrelated empty folders
* **Removed code:** dead code that vulture and knip found.
* **New docs:** SECURITY.md, a quick start and third-party notices.

### Fresh installs

* A fresh clone starts with `docker compose up -d --build` and nothing by hand. A one-shot `init` service hands empty
  data folders to the unprivileged user, and makes the broker's certificate when there is none.

### Tests and e2e

* A Playwright Test harness that drives several browsers in one test. End-to-end specs cover:
  * adding a song on the real pipeline
  * solo singing, in tune and off key
  * a whole night with a TV, a remote and three phones
  * phone edge cases
  * your music
  * checking the notes
  * the listening lab
  * passkeys under the CSP
  * the old `night.mjs`, ported and retired
  * a sweep of every page
* The old smoke and night scripts are retired: the Playwright suite is the end-to-end check.
* `scripts/test-changed.sh`:
  * records a tree that passed and skips running it again
  * takes the full-check lock only around its server sections
  * runs the e2e in everything mode
* Test servers:
  * take ports below the ephemeral range
  * leave no containers, volumes or npm homes behind
  * give each test its own topic
  * cap the test Redpanda's memory
* Host route tests use deterministic authenticator codes.
* A pinned duplication scan, and a report of complexity hot spots.
* CI's full job prints each browser test as it runs, fails fast with the stack's logs if one hangs, and uploads the
  Playwright traces. The leftover wasm-pitch prototype workflow is gone.

### Redeploy from 0.1.0

Do these in order. The commands assume the `https` profile; leave `--profile https` out if you don't use it.

1. **Let the queue drain, then back up.** Redpanda is recreated, and its data is a tmpfs, so a separation still queued
   is lost. With the 0.1.0 stack still running:

   ```bash
   docker compose exec -T postgres pg_dump -U karaoke --format=custom karaoke > catalog-before-0.2.0.dump
   docker compose --profile https down
   sudo cp -a "${MINIO_DATA_DIR:-./data/minio}" minio-before-0.2.0
   ```

   Use your own `POSTGRES_USER` and `POSTGRES_DB` if you changed them. docs/storage.md says how to restore a dump.
   Keep both copies somewhere other than this disk.
2. **Update the code** to 0.2.0 (`git pull` on `main`, or check out the release).
3. **Add the new values to `.env`.** Copy each one from `.env.example`.

   | Value | When | Default | Notes |
   |---|---|---|---|
   | `REDPANDA_SASL_USER` | **required** | none | For example `karaoke`. Compose refuses to start without it. |
   | `REDPANDA_SASL_PASSWORD` | **required** | none | `openssl rand -hex 24`. Use hex, with no `:`. |
   | `KARAOKE_MCP_TOKEN` | required with the `mcp` profile | none | `openssl rand -hex 24`. Without it the MCP server doesn't start. |
   | `KARAOKE_MCP_SCOPES` | optional | blank: read-only | `queue`, `admin` or `queue,admin` add the action tools. |
   | `REDPANDA_TLS_DIR` | optional | `$KARAOKE_DATA_DIR/redpanda-tls` | The broker's certificate folder. See below. |
   | `DATA_UID`, `DATA_GID` | optional | `10001`, `10001` | The user MinIO, Caddy and the backup run as. |
   | `IMPORT_SEPARATION_OPTIONS` | optional | `fast,melband,high,bsr368` | The separation options an import runs, fastest first. |
   | `MAX_UPLOAD_MB` and the other `MAX_*` caps | optional | 100 MB, 64 KiB manifest, 1 MiB lyrics and sidecar, 10 MiB cover, 1800 s audio | Raise Caddy's `max_size` in ops/Caddyfile if you raise the upload or cover cap. |
   | `TRUSTED_PROXIES` | optional | the compose subnet | Who `X-Forwarded-For` is believed from. Never `*`. |
   | `COMPOSE_SUBNET` | optional | `10.201.164.0/24` | Change it only if it clashes with a network you use. |

   - **The Redpanda TLS certificate** (`REDPANDA_TLS_DIR`) needs no step of yours: the `init` service runs
     `ops/redpanda-tls.sh` when `ca.pem` is missing. To keep it somewhere else, set `REDPANDA_TLS_DIR` and run
     `ops/redpanda-tls.sh` yourself first. `ops/redpanda-tls.sh --force` rotates it; restart the stack after.
   - The phone-room limits (`PHONE_*`) and share-link view limit keep their built-in defaults. docs/security/phone-rooms.md
     lists them.
4. **Hand the data folders to the unprivileged user, once.** In 0.1.0 MinIO, Caddy and the backup ran as root, so their
   folders belong to root. `init` only hands over *empty* folders, so an existing install does this by hand, as root,
   with the stack stopped (it was stopped in step 1), **before the first start of the new images**. If you skip it,
   MinIO, Caddy and the backup job, which now run as `DATA_UID`, can't write their folders:

   ```bash
   sudo ops/migrate-data-ownership.sh --dry-run   # what it would change
   sudo ops/migrate-data-ownership.sh
   ```

   It runs `chown -R` with `DATA_UID:DATA_GID` on `MINIO_DATA_DIR`, `CADDY_DATA_DIR` and `BACKUP_DATA_DIR`. It reads
   those settings from `.env`, so set `DATA_UID` and `DATA_GID` first if you change them. It leaves Postgres and the music
   folder alone. Afterwards your own login needs `sudo` to read those folders.
5. **Rebuild and start:**

   ```bash
   docker compose --profile https up -d --build
   ```

   Add `--profile mcp` for the MCP server. It needs the `https` profile, because Caddy serves it at
   `https://<host>:HTTPS_PORT/mcp`.
   - **Database migrations 0007 to 0010** (hosts, host actions, turn players, queue owners) run by themselves when
     `karaoke-app` starts (Alembic upgrades to head). There's no separate command. They only add tables and columns, and
     existing rows are kept, so a 0.1.0 database needs no data step.
   - Queue entries from before the upgrade have no owner or player. That's expected, and they still play.
   - The separator's models download again into the new `separation-tmp` volume.
   - Lyric corrections are stored beside each song's own lyrics in the MinIO lyrics bucket (`<song id>.edited.json`), so
     they need no migration either.
6. **Check the stack:**

   ```bash
   docker compose ps -a init                  # Exited (0); its log says what it left alone
   docker compose --profile https ps          # every service up, and healthy where it has a check
   curl http://localhost:8000/health          # {"status":"ok","service":"karaoke-app"}
   ```

   With the `mcp` profile, `mcp-service` should show `healthy`.
7. **Make the first host, now that the new app is up.** After the upgrade no account is a host, and the API key no longer
   opens the managing routes (see the note below). Until there's a host, nobody can delete songs, correct notes or
   lyrics, or grant hosts. Making a host needs the new app running, so it comes after the start, not before:
   1. sign in once on the site with the player you want (or sign up)
   2. turn on an authenticator app or a passkey on the Account page
   3. run:

   ```bash
   docker compose exec karaoke-app /app/.venv/bin/python -m host_cli grant <name>
   ```

8. **Your own tools:**
   - anything that talks to the broker on `localhost:19092` now needs the login and TLS (`REDPANDA_SASL_USER`,
     `REDPANDA_SASL_PASSWORD`, `REDPANDA_TLS_CA=./data/redpanda-tls/ca.pem`)
   - the broker, console and MinIO ports now listen on `127.0.0.1` only, so reach them over an SSH tunnel from another
     machine

   docs/security/containers-and-network.md has the details.

### Redeploy notes: the API key now opens only the scripts' routes

Bead `karaoke-security-api-key-scope`. `KARAOKE_API_KEY` used to open every managing route. It now opens only the routes
the scripts call:

* `POST /api/v1/songs` (ingest, the batch runner, curl)
* `POST /api/v1/songs/{id}/reprocess` and `POST /api/v1/reprocess`
* `PUT /api/v1/songs/{id}/stems/active` (the batch runner)
* `POST /api/v1/music/import` (the MCP server)

A signed-in host ([docs/security/hosts.md](docs/security/hosts.md)) still opens those, and is now the only way into
the rest: deleting a song, note and lyric corrections, word timing, the lyrics and cover backfills, the debug pitch
traces, and granting or revoking hosts. A request with only the key gets `401` there.

Before you redeploy:

* **Make a host first** if you have none: sign up, turn on an authenticator app or a passkey, then run
  `docker compose exec karaoke-app /app/.venv/bin/python -m host_cli grant <name>`. `POST /api/v1/hosts` with the key
  no longer works. "First" means as soon as the new app is up, not before: coming from 0.1.0, the host role and
  `host_cli` arrive with this release (step 7 above).
* **Scripts of your own** that send the key to any other route stop working; do that from a host's browser instead.
  The batch runner and the MCP server need no change.
* **The pages** already use a host's session instead of the key. Someone who is not a host can still paste the key to
  upload, but no longer to correct notes or get word timing.

## 0.1.0

First public version.

* Ingest API for song packages (`POST /api/v1/songs`) with API-key authentication; UUID song ids.
* Separation with audio-separator (`high` and `fast` presets) and notes with SwiftF0; only the separator uses the GPU.
* Player with piano roll, timed lyrics, microphone input, live scoring, latency calibration and a results screen.
* Song entry page with upload progress and per-stage status.
* Synthesised test audio; end-to-end tests through the services and through the API.
