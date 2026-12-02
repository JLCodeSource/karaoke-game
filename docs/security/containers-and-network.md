# Containers and network: audit

Bead `karaoke-security-containers-and-network`, part of the security sweep (`karaoke-security-sweep`).
Goal: every container runs with the least it needs, and only the app is reachable from the home LAN.
Tests: `tests/test_compose_security.py` (ports, secrets, users, filesystems), `tests/test_caddyfile.py` (Caddy),
`tests/test_compose_redpanda.py` (broker login, pinned images), `tests/test_compose_nonroot.py` and
`tests/test_compose_migration.py` (MinIO, Caddy and the backup as non-root, and the one-off ownership script), and
`tests/test_compose_proxy.py` (trusted proxies and the pinned network).

## Every service

"LAN" is a phone or laptop on the home network. "Published" means the compose file maps a port on the host.
Everything else talks over the compose network, where nothing is published.

| Service | For | Published (host → container) | LAN can reach it | Runs as | Root filesystem | Secrets come from |
| --- | --- | --- | --- | --- | --- | --- |
| `karaoke-app` | phones, the TV player, the batch runner | `HOST_PORT_API` (8000) → 5000 | **yes, on purpose**: it is the game | `app` (uid 1000) | read-only, `/tmp` tmpfs 256 MB, music folder read-only | `.env`: `KARAOKE_API_KEY`, `MINIO_*`, `POSTGRES_PASSWORD`, `REDPANDA_SASL_*` |
| `caddy` (profile `https`) | phones that need HTTPS for microphone and camera | `HTTPS_PORT` (8443) → 443, `HTTP_PORT` (8088) → 80 | **yes, on purpose** | `DATA_UID` (10001), no capabilities | writable `/data` (certificates), `/config` tmpfs | none |
| `separation-service` | the game's own broker traffic; health for humans | `HOST_PORT_SEPARATION` (5002) → 5000 | no: `127.0.0.1` | `vscode` (uid 1000), no sudo | read-only, `/tmp` on a disk volume (the model cache) | `.env`: `MINIO_*`, `REDPANDA_SASL_*` |
| `notes-service` | broker traffic; health for humans | `HOST_PORT_NOTES` (5003) → 5000 | no: `127.0.0.1` | `app` (uid 1001) | read-only, `/tmp` tmpfs 256 MB | `.env`: `MINIO_*`, `REDPANDA_SASL_*` |
| `redpanda` | the three services above; tools on this machine | Kafka `HOST_PORT_KAFKA` (19092), schema registry `HOST_PORT_SCHEMA` (18081), HTTP proxy `HOST_PORT_PROXY` (18082), admin `HOST_PORT_ADMIN` (19644 → 9644) | no: all `127.0.0.1` | `redpanda` (image) | writable, data on tmpfs (`redpanda-data`) | `.env`: `REDPANDA_SASL_USER`, `REDPANDA_SASL_PASSWORD` (SCRAM; every client logs in) |
| `console` | whoever debugs topics, on this machine | `HOST_PORT_CONSOLE` (8080) | no: `127.0.0.1` | `redpandaconsole` (image) | writable | `.env`: `REDPANDA_SASL_*` (logs in to the broker) |
| `minio` | the services; this machine's browser for its console | API `HOST_PORT_MINIO` (9000), console `HOST_PORT_MINIO_CONSOLE` (9001) | no: both `127.0.0.1` | `DATA_UID` (10001), no capabilities | writable, data in `MINIO_DATA_DIR` | `.env`: `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD` |
| `postgres` | `karaoke-app`, `postgres-backup` | none | no: not published at all | `postgres` (the image starts as root, then drops to it) | writable, data in `POSTGRES_DATA_DIR` | `.env`: `POSTGRES_PASSWORD` |
| `postgres-backup` | nightly dump | none | no | `DATA_UID` (10001), no capabilities | writable `/backups` (`BACKUP_DATA_DIR`) | `.env`: `POSTGRES_PASSWORD` |

Secrets are only ever `${NAME}` or `${NAME:?hint}` in the compose files, so a missing one stops the stack instead of
falling back to a built-in. The test also checks that no secret is a Docker build argument or `ENV` of a shipped image
(the first, test-only build stage does take MinIO build arguments in CI; it is not part of the final image).
`.env.example` has an entry for every variable compose needs, and its secrets are blank or the obvious placeholder
`change-me-please`; a test resolves the whole stack from it.

The `POSTGRES_USER`, `POSTGRES_DB` and `MINIO_*` *names* in `.env.example` are not secrets and keep their defaults.

### The one rule the test enforces for ports

`tests/test_compose_security.py` reads the resolved compose files and fails on any published port that does not name
`127.0.0.1`, unless it is in `LAN_ALLOWED` with a reason: only `karaoke-app:5000`, `caddy:443` and `caddy:80` are.
Adding a LAN-wide port means adding it there with a reason, which a reviewer sees.

## What was found and what changed

| # | Finding | Change |
| --- | --- | --- |
| 1 | Redpanda's Kafka, schema registry, proxy and admin ports, its console, both MinIO ports (the API and the console) and the separation and notes health ports were published on every interface: anyone on the LAN could read the queue and, with the MinIO login, every song. | All bound to `127.0.0.1`. The e2e tests and the `utils/` tools reach them through `localhost` as before (a tool on this machine that used the LAN address needs `localhost`); Redpanda still advertises `localhost:<port>`, which is now exactly right. |
| 2 | `docker-compose.e2e.yml` gave `KARAOKE_API_KEY` a built-in default (`e2e-api-key`). | Removed: the key comes from the environment like the live stack's. `scripts/test-changed.sh` and CI already export one. |
| 3 | The separator's image gave its user `sudo` with no password, so any code execution in it was root. | Removed `sudo` and the sudoers entry. The user stays `vscode`/1000 so file ownership does not change. |
| 4 | None of our containers dropped capabilities or forbade privilege gain; their roots were writable. | `cap_drop: [ALL]`, `no-new-privileges`, `read_only: true` with a writable `/tmp` (an anchor, `x-hardened`). The app and notes images now start `/app/.venv/bin/python` directly, because `uv run` needs a writable `~/.cache/uv` and the containers exit without it. |
| 5 | Caddy had no cap on request bodies and no security headers. | `request_body { max_size 312MiB }` on the app route, `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`, and no `Server` header. TLS stays at Caddy's defaults, now written down as `protocols tls1.2 tls1.3`. |
| 6 | Redpanda took any client on its Kafka port, and its image and the console's were `:latest`. | SASL/SCRAM on the Kafka API: one superuser, created at start from `REDPANDA_SASL_USER` / `REDPANDA_SASL_PASSWORD` (required in `.env`). `shared/utils/redpanda.py`, the three services, the console, the e2e stack and the test servers log in (`kafka_auth_settings()`); a test proves a client with no login, or a wrong one, is refused by the real broker. Both images are pinned by digest (Redpanda v25.3.18, the version the tests already ran). |
| 7 | MinIO, Caddy and `postgres-backup` ran as root. | They run as `DATA_UID:DATA_GID` (10001 by default) with `cap_drop: [ALL]` and `no-new-privileges` (an anchor, `x-unprivileged`). Caddy binds 80/443 with the `net.ipv4.ip_unprivileged_port_start=0` sysctl, and has a tmpfs `/config`. Existing data folders are handed over by `ops/migrate-data-ownership.sh`, run once by hand. |
| 8 | `karaoke-app` reads `TRUSTED_PROXIES`, but compose never passed it, and the network's subnet moved with Docker's pool, so a default of "Docker's bridge range" was a guess. | `TRUSTED_PROXIES` is forwarded from `.env`. The compose network is pinned to `COMPOSE_SUBNET` (10.201.164.0/24, a small private 10.x network outside every range Docker hands out: on a machine with a few projects each 172.17-172.31 /16 and the 192.168 blocks are taken, and Docker refuses a network that overlaps another), and unset `TRUSTED_PROXIES` means exactly that subnet. |

### The body limit

`312MiB` is 3 × `MAX_UPLOAD_MB` + 2 MiB + `MAX_COVER_BYTES` with the defaults (`DEFAULT_MAX_UPLOAD_MB` and
`DEFAULT_MAX_COVER_BYTES` in `karaoke_app/settings.py`, which the test reads): a song upload can carry three audio parts,
the optional cover (10 MiB), plus the manifest (64 KiB), lyrics (1 MiB) and form framing. `body_limit.py` enforces the
same total inside the app. If you raise `MAX_UPLOAD_MB` or `MAX_COVER_BYTES` in `.env`, raise this figure too, or Caddy
refuses uploads the app would accept (the test only guards the defaults).
Caddy's limit also covers the player's other POSTs, which are all tiny.

### TLS and headers

Caddy's defaults are already TLS 1.2 and 1.3 with modern ciphers, and `admin off` keeps its admin API closed.
HSTS lasts 180 days; browsers ignore it for an IP address (phones usually open the game by LAN IP), so it only matters
when `KARAOKE_HOST` is a name.

Caddy also sends a `Content-Security-Policy` and `X-Frame-Options: SAMEORIGIN`. The pages have no inline script or
event handler (a test checks), so `script-src` has no `unsafe-inline` or `unsafe-eval`. `frame-ancestors 'self'` lets
TV mode frame the player on the same origin and nothing else. What is looser than `default-src 'self'`, and why:

| Directive | Allowed | Why |
| --- | --- | --- |
| `script-src` | `blob:` | The vendored key shifter (Signalsmith Stretch) builds its audio worklet from a Blob URL. |
| `script-src` | `'wasm-unsafe-eval'` | The shifter's WebAssembly. Without it the shifter stalls silently, so the smoke test asks it for its latency. |
| `style-src` | `'unsafe-inline'` | Every page has an inline `<style>` block and a few `style=` attributes. Moving them out is a follow-up. |
| `media-src` | `blob:` | Mock mode and the lab play audio from a Blob URL. |

WebAudio, the microphone's `AudioWorklet` (a file on the same origin), WebRTC (a peer connection is not governed by
`connect-src`), the queue's `EventSource` and the phone's same-origin WebSocket all run under it: `smoke.mjs` and
`night.mjs` serve every page under the policy in `frontend/e2e/csp.txt`, and `tests/test_caddyfile.py` keeps that copy equal to
the Caddyfile's. Old browsers that do not let `'self'` cover a WebSocket (Safari before 15) would need `ws:` added.
The plain-HTTP port (the app itself, without Caddy) sends no policy yet: see the follow-ups.
The microphone and camera must stay allowed, so there is no `Permissions-Policy`.

## Caches go to `/tmp`

A read-only root also makes `~/.cache` and site-packages unwritable, so every image sets, in its Dockerfile:
`XDG_CACHE_HOME=/tmp/.cache` (pooch, torch.hub, platformdirs) and, in the separator only (the one image whose lock has
numba, through librosa), `NUMBA_CACHE_DIR=/tmp/numba-cache`. numba otherwise caches next to librosa and fails with
"no locator available for file". `/tmp` is writable in each service (a volume for the separator, a tmpfs for the
others); the tests `test_numba_caches_compiled_code_inside_a_writable_mount` and
`test_user_caches_go_to_a_writable_mount_not_the_read_only_home` enforce it. No image has matplotlib or the
Hugging Face libraries, so there is no `MPLCONFIGDIR` or `HF_HOME`: a library added later that writes beside
itself needs the same treatment.

## Users: why each one

All three of our images end as a non-root user, with no sudo. The separator's GPU does not need root: the NVIDIA
runtime hands the device to the container, and the CUDA libraries come in the Python wheels.

The third-party images are not ours to rebuild, so compose sets their user. Redpanda and its console run as their own
non-root users. MinIO (`pgsty/silo`), `postgres-backup` (the `postgres` image's `pg_dump`) and Caddy run as
`DATA_UID:DATA_GID`, default 10001:10001, with every capability dropped. That user must own what they write:
`MINIO_DATA_DIR`, `CADDY_DATA_DIR` and `BACKUP_DATA_DIR`. Postgres starts as root only to fix ownership of its data
folder, then drops to `postgres`.

Checked by hand on the real images with folders owned by 10001: MinIO starts and writes, Caddy starts and issues its
local certificate into `/data`, and the backup user writes `/backups` and finds `pg_dump`. The e2e stack uses RAM-backed
named volumes owned by that user (a new named volume is root's).

### The ownership migration (once, as root, by hand)

`ops/migrate-data-ownership.sh` runs `chown -R -h DATA_UID:DATA_GID` on those three folders, taking their paths and the
user from the environment or `.env`, with compose's defaults. It makes a folder that does not exist (left to Docker it is
created as root). It never touches Postgres's or the music folder, refuses to run unless root, and `--dry-run` prints
what it would do and needs no root. Nothing calls it: not compose, not `scripts/`, not CI (a test checks), so it runs
only when you type it. It is needed on a fresh install too, once, before the first start.

## Redpanda's login

Every client reads `REDPANDA_SASL_USER` and `REDPANDA_SASL_PASSWORD`; both set means SCRAM-SHA-256 over the broker's
plain listener, neither means no login (the unit tests' fakes), one of them is an error. The password is split from the
user at the first `:` by Redpanda's bootstrap setting, so use hex (`openssl rand -hex 24`). Redpanda's data is a tmpfs, so
a new password in `.env` takes effect on the next start with nothing to migrate.

What is **not** covered: the schema registry (`18081`), the HTTP proxy (`18082`) and the admin API (`19644`) stay
unauthenticated, and the Kafka login travels in the clear. All of them are bound to `127.0.0.1` or the private compose
network, so only this machine can reach them; see the follow-ups.

## What a redeploy changes

Not applied to the running stack. Before the next `docker compose up -d --build` (plus `--profile https` if on), the
user does these, in this order:

1. **Add the Redpanda login to `.env`** (copy the two new lines from `.env.example`): `REDPANDA_SASL_USER=karaoke` and
   `REDPANDA_SASL_PASSWORD=$(openssl rand -hex 24)`. Without them compose refuses to start the stack.
2. **Stop the stack, then migrate the data folders once, as root:**

   ```bash
   docker compose --profile https down
   sudo ops/migrate-data-ownership.sh --dry-run
   sudo ops/migrate-data-ownership.sh
   ```

   After this `MINIO_DATA_DIR`, `CADDY_DATA_DIR` and `BACKUP_DATA_DIR` belong to uid 10001 (`DATA_UID` and `DATA_GID`
   in `.env` change that). Your own login can no longer read them without `sudo`, so a backup tool or `ls` you run by
   hand on those folders needs it too. The Postgres data and the music folder do not change owner.
3. **Redeploy:** `docker compose up -d --build` (plus `--profile https`).

What the redeploy then does:

- **Redpanda is recreated**, with SASL on, from the pinned image (v25.3.18) instead of `:latest`. Its data is a tmpfs,
  so topics and anything queued are lost, as on every recreation. Tools of yours that talk to the broker on
  `localhost:19092` (the `utils/` CLI, a script using `kafka-python`) need the same two variables in their environment.
  The console is recreated pinned and logs in on its own.
- **The network is recreated** with the pinned subnet 10.201.164.0/24 (it had one Docker picked: 172.21.0.0/16 on this machine), so the old network goes and every container
  gets a new address; nothing addresses them by IP. If that subnet clashes with a network you use, set
  `COMPOSE_SUBNET` in `.env` first (`docker network ls -q | xargs docker network inspect --format '{{.Name}} {{range
  .IPAM.Config}}{{.Subnet}} {{end}}'` lists the taken ones). With the `https` profile on, the app now trusts
  `X-Forwarded-For` only from that subnet (before it was 172.16.0.0/12); `TRUSTED_PROXIES` in `.env` overrides it.
- **MinIO, Caddy and the backup are recreated** as uid 10001 with no capabilities. Caddy's certificates and local
  authority in `CADDY_DATA_DIR` are kept (phones need not reinstall it); its autosaved config in the new tmpfs
  `/config` starts empty and is rebuilt from the Caddyfile.
- **Earlier changes of this sweep, if the stack has not been redeployed since:**
  - **Ports move.** On the host, these stop listening on the LAN and listen on `127.0.0.1` only: 18081, 18082, 19092,
    19644 (Redpanda), 8080 (console), 9000 and 9001 (MinIO), 5002 and 5003 (health). Anything on another machine that
    used them, such as a laptop pointed at `http://<this-machine>:9001`, now needs an SSH tunnel or to run on this
    machine. 8000, 8443 and 8088 are unchanged.
  - **The app, notes and separator containers are recreated** with new images and read-only roots. A new named
    volume, `separation-tmp`, holds the separator's `/tmp`, including its downloaded models: they download once more.
    Caddy picks up the new headers and body limit.
  - Check those too: `docker compose exec karaoke-app touch /app/x` fails with "Read-only file system".
- **Not changed by this bead:** the published ports, the app, notes and separator containers (they only gain the login's
  two environment variables), and the data of Postgres and MinIO.
- **Check afterwards:** `docker compose ps` shows everything up; `curl http://localhost:8000/health`;
  `docker compose exec minio id` shows uid 10001; `docker compose logs redpanda | grep -i sasl` shows no refusals from
  our services; and a client with no login is refused:
  `docker compose exec redpanda rpk topic list -X brokers=localhost:9092` fails with an authentication error.

## Health endpoints

`/health`, `/ready`, `/status`, `/metrics` answer without a login. They return the service name and status (the notes
service adds whether its handler is running). None returns a version, a path, a stack trace or the hardware: the
separator's device and GPU name were removed from `/health` (`karaoke-security-health-detail`, see
`attempt-limits-and-health.md`), and the separation and notes ones are loopback-only.

## Follow-ups (beads)

- Authenticate or remove the other Redpanda HTTP APIs (schema registry, HTTP proxy, admin API) and add TLS to the
  broker: today the login is SCRAM over plain TCP, and the HTTP APIs have none; all are loopback or compose-network only.
- Send the same policy from the app for the plain-HTTP port (needs a middleware line in `karaoke_app/main.py`), and move
  the inline `<style>` blocks into a stylesheet so `style-src` can drop `'unsafe-inline'`.
