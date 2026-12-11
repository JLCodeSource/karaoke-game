# Hosts: managing songs and the night without the shared key

Bead `karaoke-players-host-role`. Before this, the only admin power was the shared `KARAOKE_API_KEY`: one secret for
everyone, pasted into pages, with no record of who used it and no way to take it back from one person. A **host** is a
normal player account with the host role. A host does from their own signed-in session what the key allows, and every
change they make is logged.

Above hosts sits the **administrator**, who also manages the accounts and approves new ones: [admins.md](admins.md).

Code: `players.py` (the role and second-factor sessions), `auth.py` (the guard), `host_audit.py` (the log and the
grant/revoke helpers), `hosts_routes.py` (HTTP), `host_cli.py` (command line). Tests: `tests/test_hosts.py`,
`tests/test_host_routes.py`, `tests/test_host_cli.py` (real Postgres), and the route inventory in
`tests/test_security_api_auth.py`.

## Who may be a host

- **A host must have a second factor**: an authenticator app (TOTP) or a passkey on their account. Granting the role to
  a player without one is refused (HTTP 409; the command line says so and exits 1).
- **A host's powers need a second-factor sign-in.** Each session records whether it was started with the authenticator
  code or a passkey (`player_sessions.second_factor`). A host who signs in with the password alone (possible when they
  have a passkey but no app) is an ordinary player in that session.
- **The check runs on every request**: the session must be unexpired and second-factor, the player must still be a host,
  and must still have an authenticator app or a passkey. Revoking the role, or removing the last second factor, takes
  effect on the next request, without signing anyone out.

## What a host can do

A host's session opens every managing route. The API key opens only the routes scripts call (bead
`karaoke-security-api-key-scope`); the route inventory names the two guards ([api-auth.md](api-auth.md)):

| Guard | Routes | Who |
| --- | --- | --- |
| `host-or-key` (`auth.host_or_key`, with the audit log `auth.require_host_or_key`) | `POST /api/v1/songs`, `POST /api/v1/songs/{id}/reprocess`, `POST /api/v1/reprocess`, `PUT /api/v1/songs/{id}/stems/active`, `POST /api/v1/music/import`, `POST /api/v1/music/files/import` | a host, or the key: the batch runner, ingest with curl, the MCP server |
| `host` (`auth.host_only`, with the audit log `auth.require_host`) | every other managing route: deleting a song, note and lyric corrections, word timing, the lyrics and cover backfills, the debug pitch traces, the hosts routes and the audit log | a host only; the key alone is `401` |

- **On the scripts' routes, a key that is sent is always checked**, so a wrong key is refused (401) even from a host's
  browser; it never falls back to the session.
- **On the host routes, a key is ignored**: it neither opens them nor trips a host whose browser still stores one.
- **A host session counts only from this site's own pages.** The guard includes `same_origin`, so another site's page
  cannot use a host's cookie (403). Scripts send no `Origin` and are not affected.
- **With no `KARAOKE_API_KEY` set**, a request with a key to a script route is still 503 (the key is disabled), but
  hosts can still sign in and manage songs.

## Making the first host, and the others

| How | Who can | Command |
| --- | --- | --- |
| Command line, on the server | whoever can run commands in the app container | `docker compose exec karaoke-app /app/.venv/bin/python -m host_cli grant <name>` (also `revoke <name>`, `list`) |
| HTTP as a host | any host | `POST /api/v1/hosts {name}`, `DELETE /api/v1/hosts/{player_id}`, `GET /api/v1/hosts` |

The player signs up first (any name), turns on an authenticator app or adds a passkey on the account page, and is then
granted the role. A host can grant and revoke any host, including themselves; if the last host is revoked, the command
line makes a new one. The API key no longer can (`401`).

## The audit log

`host_actions` (migration 0008) has one row per action: **when** (`at`), **who** (`actor`: the host's name at the time,
`API key` or `command line`, plus the host's player id) and **what** (`action`, and `target` for a grant or revoke).

- Every change through a managing route, by a host or by the key, is logged as `<METHOD> <path>`, for example
  `DELETE /api/v1/songs/<id>`. The row is written when the guard lets the request through, before the route runs, so a
  request that then fails (404, 422) is still logged as attempted.
- Granting and revoking are logged as `grant host` / `revoke host` with the player's name, whether from HTTP or the
  command line. Reads (`GET`) are not logged.
- `GET /api/v1/host-actions` lists the newest 500, newest first, to hosts.
- The actor's name is copied into the row, so the log reads right after a rename. When a host deletes their account the
  player id is cleared (`ON DELETE SET NULL`) and the name stays.
- Nothing in a row is secret: no key, cookie or request body is stored.
- **Retention.** The app trims the log when it starts and then once a day (`HostAuditPruner`, a background task like the
  status tracker; a failed round is logged and tried again the next day). Route-change rows older than
  `HOST_AUDIT_KEEP_DAYS` (default 180) go; `grant host` and `revoke host` rows are kept longer, until they are older than
  `HOST_AUDIT_KEEP_GRANTS_DAYS` (default 720). A value of 0 keeps that kind of row for ever. Both are optional entries in
  `.env`. Tests: `karaoke_app/tests/test_host_audit_prune.py`.

## The pages: no key in the browser

No page has a field for the API key, keeps it in the browser (`sessionStorage`) or sends an `X-API-Key` header
(bead `karaoke-no-key-in-browser`). The key is for scripts and the API only. The pages ask `GET /api/v1/me` first; its
`host` field is true only for a session that has host powers (the same test as the guard), and then the session cookie
carries every request. An action that needs a host, tried without one, says "Sign in as a host to ..." with a link to the
account page, and sends nothing. Code: `frontend/js/host-key.ts`. Tests: `frontend/tests/no-key-in-browser.test.ts`.

| Page | What needs a host |
| --- | --- |
| Add a song (`add.html`) | the upload |
| Library (`index.html`) and Your music (`music.html`) | adding or importing songs |
| Player (`player.html`) | "Get word timing" |
| Check the notes (`melody.html`) | saving and reverting note corrections |

A request that is refused (`401`) says to sign in again as a host: the session has expired, or the role or the second
factor was taken away.

## The queue: guests and hosts

The rule, decided by the coordinator for this bead (the maintainer can change it): **guests keep the open queue for
their own turns; only hosts can remove or reorder anyone's turn, and starting the next turn stays open to every
screen.**

- **Who queued a turn.** Queueing a turn gives the browser a `karaoke_guest` cookie if it has none: 192 random bits
  from `secrets`, HttpOnly, SameSite=Lax, Secure over HTTPS, 30 days. It has its own name and is never used for
  sign-in. The turn keeps only a SHA-256 hash of it (`queue_entries.added_by`, migration 0010), so the database never
  holds the cookie, and the owner is compared in constant time (`queue_rules.same_owner`). A browser is a guest here
  even when a player is signed in on it.
- **Guests** may move or remove only the turns their browser queued; anyone else's is `403`. Turns queued before
  migration 0010 have no owner, so only a host can change them.
- **`added_by` is not `player_id`.** `queue_entries.player_id` (migration 0009) is set only when a signed-in player
  queues a turn with their own name among the singers, so their score reaches their account. It is empty for guests,
  and for a turn someone queues for other singers, so it cannot say who may change a turn; `added_by` covers every
  browser that queues.
- **Hosts** (a second-factor session, as for the managing routes) may move or remove any turn. Each such change goes in
  the audit log as `<METHOD> <path>`, like the managing routes; a guest's changes to their own turns are not logged.
- **The TV is a host's screen for accounts.** A turn's result reaches a player's account, and its video is kept at all,
  only from a TV with a host signed in ([api.md](../api.md#whose-a-turns-result-is)). The host vouches for the screen;
  the turn still decides whose account it is, never the host. With no host the TV still saves each turn's result,
  every singer as a guest, so the night's board works, and it says so on screen. These saves are not in the audit log:
  they are the TV's routine, one per turn, not a host managing anything.
- **Starting the next turn stays open to every screen.** The TV starts the next turn by itself when a song ends, and
  the remote's big button does the same; neither is signed in. Taking someone's turn out while they sing is a remove,
  so it is a host's (or their own).
- `GET /api/v1/queue` says per turn whether it is `mine`, and whether the viewer is a `host`. The remote and the
  player's queue list draw the move and remove buttons only where they are allowed.

## Decided for now, and open

- **The key is scoped to the scripts' routes** (bead `karaoke-security-api-key-scope`, see the table above and the
  redeploy notes in `CHANGELOG.md`).
- **No limit on the log's size.** It grows by one row per change; at a party's scale that is small. Pruning can come
  with backups.
- **Turns follow the browser, not the account.** A signed-in player's turns belong to the browser they queued them
  on.
