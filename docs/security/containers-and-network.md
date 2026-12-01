# Containers and network: audit

Bead `karaoke-security-containers-and-network`, part of the security sweep (`karaoke-security-sweep`).
Goal: every container runs with the least it needs, and only the app is reachable from the home LAN.
Tests: `tests/test_compose_security.py` (ports, secrets, users, filesystems) and `tests/test_caddyfile.py` (Caddy).

## Every service

"LAN" is a phone or laptop on the home network. "Published" means the compose file maps a port on the host.
Everything else talks over the compose network, where nothing is published.

| Service | For | Published (host → container) | LAN can reach it | Runs as | Root filesystem | Secrets come from |
| --- | --- | --- | --- | --- | --- | --- |
| `karaoke-app` | phones, the TV player, the batch runner | `HOST_PORT_API` (8000) → 5000 | **yes, on purpose**: it is the game | `app` (uid 1000) | read-only, `/tmp` tmpfs 256 MB, music folder read-only | `.env`: `KARAOKE_API_KEY`, `MINIO_*`, `POSTGRES_PASSWORD` |
| `caddy` (profile `https`) | phones that need HTTPS for microphone and camera | `HTTPS_PORT` (8443) → 443, `HTTP_PORT` (8088) → 80 | **yes, on purpose** | root (image default; see below) | writable `/data` (certificates) | none |
| `separation-service` | the game's own broker traffic; health for humans | `HOST_PORT_SEPARATION` (5002) → 5000 | no: `127.0.0.1` | `vscode` (uid 1000), no sudo | read-only, `/tmp` on a disk volume (the model cache) | `.env`: `MINIO_*` |
| `notes-service` | broker traffic; health for humans | `HOST_PORT_NOTES` (5003) → 5000 | no: `127.0.0.1` | `app` (uid 1001) | read-only, `/tmp` tmpfs 256 MB | `.env`: `MINIO_*` |
| `redpanda` | the three services above; tools on this machine | Kafka `HOST_PORT_KAFKA` (19092), schema registry `HOST_PORT_SCHEMA` (18081), HTTP proxy `HOST_PORT_PROXY` (18082), admin `HOST_PORT_ADMIN` (19644 → 9644) | no: all `127.0.0.1` | `redpanda` (image) | writable, data on tmpfs (`redpanda-data`) | none (no auth configured; see follow-ups) |
| `console` | whoever debugs topics, on this machine | `HOST_PORT_CONSOLE` (8080) | no: `127.0.0.1` | `redpandaconsole` (image) | writable | none |
| `minio` | the services; this machine's browser for its console | API `HOST_PORT_MINIO` (9000), console `HOST_PORT_MINIO_CONSOLE` (9001) | no: both `127.0.0.1` | root (image default; see below) | writable, data in `MINIO_DATA_DIR` | `.env`: `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD` |
| `postgres` | `karaoke-app`, `postgres-backup` | none | no: not published at all | `postgres` (the image starts as root, then drops to it) | writable, data in `POSTGRES_DATA_DIR` | `.env`: `POSTGRES_PASSWORD` |
| `postgres-backup` | nightly dump | none | no | root (image default) | writable `/backups` | `.env`: `POSTGRES_PASSWORD` |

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

All three of our images now end as a non-root user, with no sudo. The separator's GPU does not need root: the NVIDIA
runtime hands the device to the container, and the CUDA libraries come in the Python wheels.

The third-party images are not ours to rebuild. Redpanda and its console run as their own non-root users. MinIO
(`pgsty/silo`), `postgres-backup` and Caddy run as root inside their container; changing that could make existing data
folders (`MINIO_DATA_DIR`, Caddy's `/data`) unwritable, so it is a separate, careful change (follow-up bead).
Postgres starts as root only to fix ownership of its data folder, then drops to `postgres`.

## What a redeploy changes

Not applied to the running stack. When the user redeploys (`docker compose up -d --build`, plus `--profile https` if on):

- **Ports move.** On the host, these stop listening on the LAN and listen on `127.0.0.1` only: 18081, 18082, 19092, 19644
  (Redpanda), 8080 (console), 9000 and 9001 (MinIO), 5002 and 5003 (health). Anything on another machine that used
  them, such as a laptop pointed at `http://<this-machine>:9001`, now needs an SSH tunnel or to run on this machine.
  8000, 8443 and 8088 are unchanged.
- **No data moves.** No host folder or volume changes owner: the users and uids are the same as before.
  A new named volume, `separation-tmp`, holds the separator's `/tmp`, including its downloaded models. That folder was
  already lost whenever the container was recreated, so the models download once more after this redeploy.
- **The app, notes and separator containers are recreated** (new images, read-only roots), and Caddy picks up the new
  headers and limit. The `redpanda-data` tmpfs is unchanged.
- **Check afterwards:** `docker compose ps` shows all three healthy; `curl http://localhost:8000/health`;
  `docker compose exec karaoke-app touch /app/x` fails with "Read-only file system".

## Health endpoints

`/health`, `/ready`, `/status`, `/metrics` answer without a login. They return the service name and status; the
separator's `/health` also returns the device and GPU name. None returned a version, a path or a
stack trace, and the separation and notes ones are now loopback-only. The GPU name is a low-value leak on a path the
LAN can no longer reach. The app's own `/health` returns only its name and status. Raised as a low-priority
bead rather than changed here, since those files belong to the services.

## Follow-ups (beads)

- Redpanda has no authentication or TLS: with the ports on loopback only this machine can use it, but SASL would
  close the last gap. Pin the `redpanda` and `console` images (they are `:latest`).
- Run MinIO, Caddy and `postgres-backup` as non-root, with a data-folder ownership migration.
- Send the same policy from the app for the plain-HTTP port (needs a middleware line in `karaoke_app/main.py`), and move
  the inline `<style>` blocks into a stylesheet so `style-src` can drop `'unsafe-inline'`.
- Trim `gpu_name` and `device` from the public `/health` of the separation service.
