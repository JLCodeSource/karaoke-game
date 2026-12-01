# API authentication inventory (karaoke_app)

Audit for bead `karaoke-security-api-auth`. Every HTTP and WebSocket route of `karaoke_app`, and what protects it.
`karaoke_app/tests/test_security_api_auth.py` holds the same table (`INVENTORY`), reads the guards from FastAPI's
dependency tree, and compares it with the OpenAPI schema, so a new or re-guarded route fails a test until this page
and the table are updated.

## The guards

| Guard | What it is | Where |
| --- | --- | --- |
| **key** | `X-API-Key` header must equal `KARAOKE_API_KEY` (`hmac.compare_digest`; 503 when no key is configured, so unset means disabled, not open) | `auth.require_api_key` |
| **session** | the signed-in player's `karaoke_session` cookie (HttpOnly, SameSite=Lax); 401 without one. The API key is not a session | `players_routes.current_player` |
| **same-origin** | refuses (403) a request whose `Origin` is another site; stops a page a guest visits from driving the app (CSRF) | `players_routes.same_origin` |
| **open** | no guard; the reason is in the last column | |

Properties checked by tests:

- The key is compared with `hmac.compare_digest` (constant time); a spy test fails if `==` is used instead.
- The key, configured or sent, appears in no log line, response body or response header (401, 404 and 422 replies).
- Every destructive or private route below answers 401 without the key or session.
  The API key does not open session routes.

CORS (`main.py`): only `CORS_ORIGINS` (default localhost:8000), no credentials, methods GET/POST/PUT/DELETE.

## Routes

Files: `api` = `karaoke_app/api.py`, and so on. "Gap" means a bead has been raised (see the end).

| Method | Path | File | Protection | Why open / note |
| --- | --- | --- | --- | --- |
| GET | `/health`, `/metrics`, `/status`, `/ready` | shared/utils/endpoints | open | liveness and metrics probes; no song or player data |
| GET | `/docs`, `/redoc`, `/openapi.json` | FastAPI | open | schema only; harmless on a LAN, could be switched off in production (bead) |
| * | `/` (static player) | main | open | the web page itself |
| POST | `/api/v1/songs` | api | key | ingest |
| GET | `/api/v1/songs` | api | open | the catalog the party browses |
| GET | `/songs/{id}/status` | api | open | processing progress shown to everyone |
| GET | `/songs/{id}` | api | open | song package for the player |
| GET | `/songs/{id}/lyric-notes` | api | open | the player needs it to sing |
| POST | `/api/v1/songs/{id}/align-lyrics` | api | key | |
| DELETE | `/api/v1/songs/{id}/align-lyrics` | api | key | |
| POST | `/api/v1/songs/{id}/lrclib-words` | api | key | |
| DELETE | `/api/v1/songs/{id}/lrclib-words` | api | key | |
| POST | `/api/v1/songs/{id}/lyrics` | api | key | |
| POST | `/api/v1/lyrics/backfill` | api | key | |
| GET | `/api/v1/lyrics/backfill/{job_id}` | api | key | |
| PUT | `/api/v1/songs/{id}/lyric-offset` | api | key | |
| GET | `/api/v1/songs/{id}/melody` | api | open | melody versions; the player reads them |
| PUT | `/api/v1/songs/{id}/melody` | api | key | |
| DELETE | `/api/v1/songs/{id}/melody` | api | key | |
| GET | `/data/lyrics/{id}`, `/data/melody/{id}` | api | open | files the player loads |
| GET | `/data/accompaniment/{id}`, `/data/vocals/{id}` | api | open | audio the player loads (Range) |
| GET | `/data/stems/{id}/{option}/{stem}` | api | open | kept stems the player previews |
| GET | `/api/v1/songs/{id}/stems` | api | open | stem options listing |
| PUT | `/api/v1/songs/{id}/stems/active` | api | key | |
| POST | `/api/v1/songs/{id}/reprocess` | api | key | |
| POST | `/api/v1/reprocess` | api | key | |
| DELETE | `/api/v1/songs/{id}` | api | key | |
| GET | `/api/v1/music` | music_routes | open | the music folder browser (lists file names) |
| GET | `/api/v1/music/art`, `/api/v1/music/found-art` | music_routes | open | cover art |
| POST | `/api/v1/music/enrich` | music_routes | open | **gap**: no same-origin guard and triggers outbound lookups |
| POST | `/api/v1/music/import` | music_routes | key + same-origin | puts chosen files of the music folder in the catalog and queues separation, so it needs the key like an upload; reads only paths inside the folder (`music_scan.inside`) |
| POST | `/api/v1/players` | players_routes | same-origin | sign-up is open to anyone who can reach the game |
| POST | `/api/v1/sessions` | players_routes | same-origin | sign-in |
| DELETE | `/api/v1/sessions` | players_routes | same-origin | sign-out |
| GET | `/api/v1/me` | players_routes | open | answers "not signed in" instead of 401, so the page can tell |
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
| GET | `/api/v1/me/recordings` | recordings_routes | session | |
| DELETE | `/api/v1/me/recordings` | recordings_routes | session + same-origin | all of the caller's |
| GET | `/api/v1/recordings/{id}` | recordings_routes | session | owner only; another player's take is 404 |
| DELETE | `/api/v1/recordings/{id}` | recordings_routes | session + same-origin | owner only |
| POST | `/api/v1/debug/pitch-traces` | pitch_traces_routes | session + same-origin | size capped |
| GET | `/api/v1/debug/pitch-traces`, `/{id}` | pitch_traces_routes | key | |
| DELETE | `/api/v1/debug/pitch-traces/{id}` | pitch_traces_routes | key | |
| GET | `/api/v1/me/pitch-traces`, `/{id}` | pitch_traces_routes | session | owner only |
| DELETE | `/api/v1/me/pitch-traces`, `/{id}` | pitch_traces_routes | session + same-origin | owner only |
| GET | `/api/v1/queue`, `/api/v1/queue/events` | queue_routes | open | every screen at the party shows the queue |
| POST | `/api/v1/queue`, `/queue/next`, `/queue/{id}/move` | queue_routes | same-origin | every screen edits the queue; guests have no account. **Fixed in this audit**: they were open to cross-site requests |
| DELETE | `/api/v1/queue/{id}` | queue_routes | same-origin | as above |
| POST | `/api/v1/phone/rooms` | phone_routes | open | pairing a phone has no login; the room token is the secret. Bead `karaoke-security-phone-rooms-websocket` |
| WS | `/api/v1/phone/rooms/{code}/ws` | phone_routes | open | the room's per-side random token is checked in the handler (close 4401). Same bead |

## Residual risk of the open routes

The queue, guest scores, sign-up and phone rooms are open to anyone who can reach the game on the network. The
same-origin check stops other websites from acting, but not a person (or script) on the LAN. That is by design for a
party app, and is limited to the queue, guest scores, accounts and phone relays; no song can be created, changed or
deleted and no recording or trace read without the key or a session.

## Gaps raised as beads

- `karaoke-security-music-enrich-csrf` (P2, `music_routes.py`): `POST /api/v1/music/enrich` has no same-origin guard.
- `karaoke-security-open-write-rate-limits` (P2): no rate limit on the open write routes (queue, guest scores, sign-up,
  phone rooms).
- `karaoke-security-docs-exposure` (P2, `main.py`): switch off `/docs`, `/redoc` and `/openapi.json` outside development.
