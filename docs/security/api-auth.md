# API authentication inventory (karaoke_app)

Audit for bead `karaoke-security-api-auth`. Every HTTP and WebSocket route of `karaoke_app`, and what protects it.
`karaoke_app/tests/test_security_api_auth.py` holds the same table (`INVENTORY`), reads the guards from FastAPI's
dependency tree, and compares it with the OpenAPI schema, so a new or re-guarded route fails a test until this page
and the table are updated.

## The guards

| Guard | What it is | Where |
| --- | --- | --- |
| **key** | `X-API-Key` header must equal `KARAOKE_API_KEY` (`hmac.compare_digest`; 503 when no key is configured, so unset means disabled, not open) | `auth.require_api_key` |
| **host-or-key** | the key as above, or a signed-in **host's** session started with the authenticator code or a passkey ([hosts.md](hosts.md)); includes same-origin; a key that is sent is always checked. Only the routes scripts call (the batch runner, the MCP server). `require_host_or_key` also writes every change to the audit log | `auth.host_or_key`, `auth.require_host_or_key` |
| **host** | a signed-in **host's** second-factor session and nothing else; includes same-origin. The API key does not open it (a key that is sent is ignored). Every other managing route. `require_host` also writes every change to the audit log | `auth.host_only`, `auth.require_host` |
| **admin** | a signed-in **administrator's** second-factor session ([admins.md](admins.md)); includes same-origin. The Admin page's routes, which log each change by name | `auth.admin_only` |
| **session** | the signed-in player's `karaoke_session` cookie (HttpOnly, SameSite=Lax); 401 without one. The API key is not a session. A waiting or just-reset account is 403, except on the routes that manage the account itself | `players_routes.signed_in_account`, `current_player` |
| **same-origin** | refuses (403) a request whose `Origin` is another site; stops a page a guest visits from driving the app (CSRF) | `players_routes.same_origin` |
| **open** | no guard; the reason is in the last column | |

Properties checked by tests:

- The key is compared with `hmac.compare_digest` (constant time); a spy test fails if `==` is used instead.
- The key, configured or sent, appears in no log line, response body or response header (401, 404 and 422 replies).
- Every destructive or private route below answers 401 without the key or session.
  The API key does not open session routes.
- A host-or-key route answers 401 to a player who is not a host, and to a host whose session was not started with a
  second factor; 403 when a host's session comes from another site's page (`tests/test_host_routes.py`).
- A host route answers 401 to the API key alone (`test_host_routes_refuse_the_api_key`): the key opens only the
  scripts' routes (bead `karaoke-security-api-key-scope`).

CORS (`main.py`): only `CORS_ORIGINS` (default localhost:8000), no credentials, methods GET/POST/PUT/DELETE.

## Routes

Files: `api` = `karaoke_app/api.py`, and so on. "Gap" means a bead has been raised (see the end).

| Method | Path | File | Protection | Why open / note |
| --- | --- | --- | --- | --- |
| GET | `/health`, `/metrics`, `/status`, `/ready` | shared/utils/endpoints | open | liveness and metrics probes; no song or player data |
| GET | `/docs`, `/redoc`, `/openapi.json` | FastAPI | open | schema only; harmless on a LAN, could be switched off in production (bead) |
| * | `/` (static player) | main | open | the web page itself |
| POST | `/api/v1/songs` | api | host-or-key | ingest (the batch runner, curl) |
| GET | `/api/v1/songs` | api | open | the catalog the party browses |
| GET | `/songs/{id}/status` | api | open | processing progress shown to everyone |
| GET | `/songs/{id}` | api | open | song package for the player |
| GET | `/songs/{id}/lyric-notes` | api | open | the player needs it to sing |
| POST | `/api/v1/songs/{id}/align-lyrics` | api | host | |
| DELETE | `/api/v1/songs/{id}/align-lyrics` | api | host | |
| POST | `/api/v1/songs/{id}/lrclib-words` | api | host | |
| DELETE | `/api/v1/songs/{id}/lrclib-words` | api | host | |
| POST | `/api/v1/songs/{id}/lyrics` | api | host | |
| POST | `/api/v1/lyrics/backfill` | api | host | |
| GET | `/api/v1/lyrics/backfill/{job_id}` | api | host | |
| POST | `/api/v1/covers/backfill` | cover_routes | host | |
| GET | `/api/v1/covers/backfill/{job_id}` | cover_routes | host | |
| PUT | `/api/v1/songs/{id}/lyric-offset` | api | host | |
| GET | `/api/v1/songs/{id}/melody` | api | open | melody versions; the player reads them |
| PUT | `/api/v1/songs/{id}/melody` | api | host | |
| DELETE | `/api/v1/songs/{id}/melody` | api | host | |
| GET | `/api/v1/songs/{id}/lyric-lines` | lyric_lines_routes | open | the song's lines and a host's corrected copy |
| PUT | `/api/v1/songs/{id}/lyric-lines` | lyric_lines_routes | host | |
| DELETE | `/api/v1/songs/{id}/lyric-lines` | lyric_lines_routes | host | |
| GET | `/data/lyrics/{id}`, `/data/melody/{id}` | api | open | files the player loads |
| GET | `/data/accompaniment/{id}`, `/data/vocals/{id}` | api | open | audio the player loads (Range) |
| GET | `/data/stems/{id}/{option}/{stem}` | api | open | kept stems the player previews |
| GET | `/api/v1/songs/{id}/stems` | api | open | stem options listing |
| PUT | `/api/v1/songs/{id}/stems/active` | api | host-or-key | the batch runner chooses the stems it made |
| POST | `/api/v1/songs/{id}/reprocess` | api | host-or-key | the batch runner |
| POST | `/api/v1/reprocess` | api | host-or-key | batch reprocess of outdated songs |
| DELETE | `/api/v1/songs/{id}` | api | host | |
| GET | `/api/v1/music` | music_routes | open | the music folder browser (lists file names) |
| GET | `/api/v1/music/art`, `/api/v1/music/found-art` | music_routes | open | cover art |
| POST | `/api/v1/music/enrich` | music_routes | open | **gap**: no same-origin guard and triggers outbound lookups |
| GET | `/api/v1/music/folders`, `/api/v1/music/files` | music_folders_routes | open | the folders and their indexed files (names only) |
| GET | `/api/v1/music/browse` | music_folders_routes | host | subfolders of the mounted root; every path resolved with `music_scan.inside` |
| POST, DELETE | `/api/v1/music/folders`, `/api/v1/music/folders/{id}` | music_folders_routes | host | add (inside the root only) and forget a folder; audited |
| POST, GET | `/api/v1/music/scan`, `/api/v1/music/scan/{job_id}` | music_folders_routes | host | background scans, read-only |
| POST | `/api/v1/music/files/import` | music_folders_routes | host-or-key | import by indexed file id through the same path as `/music/import` |
| POST | `/api/v1/music/import` | music_routes | host-or-key | the MCP server calls it with the key; puts chosen files of the music folder in the catalog and queues separation, so it needs the key like an upload; reads only paths inside the folder (`music_scan.inside`) |
| GET | `/api/v1/hosts`, `/api/v1/host-actions` | hosts_routes | host | the hosts, and the audit log ([hosts.md](hosts.md)) |
| POST | `/api/v1/hosts` | hosts_routes | host | grant the role; the first host is made with `host_cli` |
| DELETE | `/api/v1/hosts/{player_id}` | hosts_routes | host | revoke the role |
| POST | `/api/v1/players` | players_routes | same-origin | sign-up is open to anyone who can reach the game |
| POST | `/api/v1/sessions` | players_routes | same-origin | sign-in |
| DELETE | `/api/v1/sessions` | players_routes | same-origin | sign-out |
| GET | `/api/v1/me` | players_routes | open | answers "not signed in" instead of 401, so the page can tell |
| GET, POST, DELETE | `/api/v1/admin/players` and below | admin_routes | admin | list, approve, refuse, disable, enable, roles, password reset, second factor, delete ([admins.md](admins.md)) |
| POST | `/api/v1/me/password` | players_routes | session + same-origin | the current password again; wrong ones are rate-limited like sign-ins |
| GET | `/api/v1/me/totp` | players_routes | session | |
| POST | `/api/v1/me/totp`, `/confirm`, `/remove` | players_routes | session + same-origin | |
| POST | `/api/v1/passkeys/options`, `/api/v1/passkeys/sign-in` | passkeys_routes | same-origin | sign-in ceremony |
| GET | `/api/v1/me/passkeys` | passkeys_routes | session | |
| POST | `/api/v1/me/passkeys/options`, `/api/v1/me/passkeys`, `/api/v1/me/passkeys/{id}/remove` | passkeys_routes | session + same-origin | |
| POST | `/api/v1/ratings` | ratings_routes | session + same-origin | |
| GET | `/api/v1/ratings` | ratings_routes | session | |
| POST | `/api/v1/performances` | performances_routes | session + same-origin | |
| POST | `/api/v1/guest-performances` | performances_routes | same-origin | guests sing without an account; the score is kept off every board until claimed |
| POST | `/api/v1/me/claim` | performances_routes | session + same-origin | |
| GET | `/api/v1/songs/{id}/leaderboard` | performances_routes | open | the board is public to the room |
| GET | `/api/v1/me/performances` | performances_routes | session | |
| DELETE | `/api/v1/me/performances`, `/{id}` | performances_routes | session + same-origin | owner only |
| POST | `/api/v1/recordings` | recordings_routes | session + same-origin | |
| POST | `/api/v1/queue/{entry_id}/result` | performances_routes | same-origin + rate limit | the TV saves the turn it played; open, so the night's board works without a host, but only a TV with a host signed in puts it on a player's account ([api.md](../api.md#whose-a-turns-result-is)) |
| POST | `/api/v1/queue/{entry_id}/recording` | recordings_routes | host session + same-origin + rate limit | the video of a sung turn from a TV with a host signed in, kept for the turn's account, never the host's ([api.md](../api.md#whose-a-turns-result-is)); once per turn, within a day |
| GET | `/api/v1/me/recordings` | recordings_routes | session | |
| DELETE | `/api/v1/me/recordings` | recordings_routes | session + same-origin | all of the caller's |
| GET | `/api/v1/recordings/{id}` | recordings_routes | session | owner only; another player's take is 404 |
| DELETE | `/api/v1/recordings/{id}` | recordings_routes | session + same-origin | owner only |
| POST | `/api/v1/recordings/{id}/shares` | shares_routes | session + same-origin | owner only; the token is shown once ([recording-share-links.md](recording-share-links.md)) |
| GET | `/api/v1/recordings/{id}/shares` | shares_routes | session | owner only; no tokens |
| DELETE | `/api/v1/shares/{share_id}` | shares_routes | session + same-origin | owner only |
| GET | `/api/v1/shared/{token}` | shares_routes | open, rate-limited | the token is the credential; kind, type and date only |
| GET | `/api/v1/shared/{token}/media` | shares_routes | open, rate-limited | the token is the credential |
| POST | `/api/v1/debug/pitch-traces` | pitch_traces_routes | session + same-origin | size capped |
| GET | `/api/v1/debug/pitch-traces`, `/{id}` | pitch_traces_routes | host | |
| DELETE | `/api/v1/debug/pitch-traces/{id}` | pitch_traces_routes | host | |
| GET | `/api/v1/me/pitch-traces`, `/{id}` | pitch_traces_routes | session | owner only |
| DELETE | `/api/v1/me/pitch-traces`, `/{id}` | pitch_traces_routes | session + same-origin | owner only |
| GET | `/api/v1/queue`, `/api/v1/queue/events` | queue_routes | open | every screen at the party shows the queue |
| POST | `/api/v1/queue`, `/queue/next`, `/queue/{id}/move` | queue_routes | same-origin | every screen edits the queue; guests have no account. **Fixed in this audit**: they were open to cross-site requests. Moving a turn is for the browser that queued it or a host (`403`), see [hosts.md](hosts.md#the-queue-guests-and-hosts) |
| DELETE | `/api/v1/queue/{id}` | queue_routes | same-origin | as above, and only the browser that queued the turn or a host |
| POST | `/api/v1/phone/rooms` | phone_routes | open | pairing a phone has no login; the room token is the secret. Bead `karaoke-security-phone-rooms-websocket` |
| GET | `/api/v1/phone/rooms` | phone_routes | host-or-key | the open rooms (code, age, time left, which sides are connected) for a host or the MCP server; never a room's tokens or the resume secret. Bead `karaoke-kdbk-rooms` |
| WS | `/api/v1/phone/rooms/{code}/ws` | phone_routes | open | the room's per-side random token is checked in the handler (close 4401). Same bead |

## Residual risk of the open routes

The queue, guest scores, sign-up and phone rooms are open to anyone who can reach the game on the network. The
same-origin check stops other websites from acting, but not a person (or script) on the LAN. That is by design for a
party app, and is limited to the queue, guest scores, accounts and phone relays; no song can be created, changed or
deleted and no recording or trace read without the key, a host's session or the player's own session.

## Gaps raised as beads

- `karaoke-security-music-enrich-csrf` (P2, `music_routes.py`): `POST /api/v1/music/enrich` has no same-origin guard.
- `karaoke-security-open-write-rate-limits` (P2): no rate limit on the open write routes (queue, guest scores, sign-up,
  phone rooms).
- `karaoke-security-docs-exposure` (P2, `main.py`): switch off `/docs`, `/redoc` and `/openapi.json` outside development.

## API docs switch and rate limits on the open write routes

Beads `karaoke-security-docs-exposure` and `karaoke-security-open-write-rate-limits`.

### The interactive API docs are off by default

`/docs`, `/redoc` and `/openapi.json` are served only when `API_DOCS` is `1`, `true`, `yes` or `on`. It is off when unset, and
`docker-compose.yml` passes `API_DOCS=${API_DOCS:-0}`, so the image never serves them unless you set `API_DOCS=1` in `.env` for
development. The route inventory test and the CORS test read the schema with `app.openapi()`, not the URL.

### Rate limits

The routes that need no login at a party are limited per client address, so one device can't flood them. The address is the real
one behind Caddy: the same `address_key` as sign-in, which trusts `X-Forwarded-For` only from the proxies in `TRUSTED_PROXIES`.
One shared limiter (`karaoke_app/rate_limit.py`, a sliding window kept in memory) serves every route, and over the limit a
request gets `429` with a `Retry-After` header in seconds. The check runs after the same-origin check, so refused cross-site
requests don't use up an address's allowance. Limits reset when the app restarts.

| Setting | Default | Routes |
|---|---|---|
| `RATE_LIMIT_WINDOW_SECONDS` | 60 | the span every limit below counts over |
| `RATE_LIMIT_QUEUE` | 120 | `POST /api/v1/queue`, `/queue/next`, `/queue/{id}/move` and `DELETE /api/v1/queue/{id}`, one allowance for all four |
| `RATE_LIMIT_GUEST_SCORES` | 30 | `POST /api/v1/guest-performances`, and the TV's turn routes: `/queue/{id}/result`, `/queue/{id}/recording` |
| `RATE_LIMIT_PHONE_ROOMS` | 60 | `POST /api/v1/phone/rooms` |
| `RATE_LIMIT_SHARED_VIEWS` | 300 | `GET /api/v1/shared/{token}` and `/media`, one allowance for both |
| `RATE_LIMIT_EXPORTS` | 20 | `GET /api/v1/songs/{id}/ultrastar`, a host's UltraStar zip download |

The defaults are far above what a phone does at a party (a song a few minutes, a few queue taps) and stop a script. Raise a limit
in the environment if one address legitimately fronts many guests (several phones behind one NAT), or lower it to be stricter.

Not covered here: account sign-up (`POST /api/v1/players`) lives in `players_routes.py`, which this change did not edit. Bead
`karaoke-security-signup-rate-limit` adds it with `same_origin_and_limited`. Reads (`GET`) and the phone-room WebSocket are not limited.
