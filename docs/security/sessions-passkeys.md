# Security audit: sessions, sign-in and passkeys

Bead `karaoke-security-sessions-passkeys`, part of `karaoke-security-sweep`.
Scope: `karaoke_app/players.py`, `players_routes.py`, `passkeys_routes.py`, `settings.py`, and the sign-in front end
(`frontend/js/account.ts`, `account-page.ts`). Tests: `karaoke_app/tests/test_security_sessions.py` (real Postgres).

## What was checked, and the result

| Area | Result | Proof |
| --- | --- | --- |
| Cookie `HttpOnly` | Already set | `test_the_session_cookie_is_http_only` |
| Cookie `SameSite` | `Lax` | `test_the_session_cookie_is_same_site_lax` |
| Cookie `Secure` | Set when the request is HTTPS or Caddy sent `X-Forwarded-Proto: https`; not on plain HTTP (a Secure cookie would never come back) | `test_the_session_cookie_is_secure_over_https_only` |
| Cookie lifetime | `Max-Age` equals the server session (30 days) | `test_the_cookie_lives_as_long_as_the_server_session` |
| Session storage | Token is random (32 bytes); only its SHA-256 is stored | read in `players.py` |
| CSRF | Every `POST`/`PUT`/`PATCH`/`DELETE` route in `players_routes.py` and `passkeys_routes.py` carries `same_origin` and answers 403 to another site's `Origin`. The test walks the routers, so a new unguarded route fails it | `test_every_state_changing_route_refuses_another_site` |
| Password sign-in rate limit | 10 failures per name and per address in 15 minutes, then 429 with `Retry-After`; even the right password waits | `test_password_sign_in_is_rate_limited` |
| Passkey sign-in rate limit | Same limiter, per address | `test_passkey_sign_in_is_rate_limited` |
| Address behind Caddy | The limit is per player address, not per proxy: uvicorn believes `X-Forwarded-For` only from `TRUSTED_PROXIES`, and Caddy sets that header from the connection (below) | `test_two_clients_behind_the_proxy_are_limited_separately`, `test_a_client_that_is_not_the_proxy_cannot_dodge_the_limit_with_a_forged_address`, `test_a_client_that_is_not_the_proxy_cannot_lock_out_someone_else_with_their_address`, `test_caddy_tells_the_app_the_client_address_in_x_forwarded_for` |
| Session expiry | Expired sessions are nobody | `test_an_expired_session_is_nobody` |
| Session fixation / rotation | Found a gap, fixed (below) | `test_signing_in_rotates_the_session_...`, `test_creating_an_account_ends_...` |
| Guest to account claiming | A claim token is not a session; claiming signs nobody in; a claimed score cannot be claimed again by another player | `test_claiming_a_guest_moves_only_unclaimed_scores_and_never_signs_in` |
| Passwords | **Passwords exist and use Argon2id** (`argon2-cffi` `PasswordHasher`); an unknown name is verified against a dummy hash so timing does not reveal names; old hashes are upgraded on sign-in | `test_passwords_are_stored_as_argon2id` |
| Passkeys | Challenges are random, single-use, bound to a purpose (and to the player when adding), expire after 5 minutes; relying party and origin come from the request host; a replayed answer is refused (existing `test_passkeys.py`) | existing tests |
| Front end | `account.ts` uses `credentials: "same-origin"`, keeps no token in JavaScript (the cookie is HttpOnly) and the only stored secret is the guest claim token, a 256-bit bearer value that is hashed server-side | read; no change needed |

## Found and changed

1. **Sessions were not rotated on sign-in.** A sign-in added a new session but left the browser's old one valid, so a
   token someone else knew (shared screen, planted cookie) outlived the next sign-in on that browser. Password,
   account-creation and passkey sign-in now end the cookie's old session first (`sign_in_as` in `players_routes.py`).
2. **Unanswered passkey challenges were unbounded.** `/api/v1/passkeys/options` is anonymous and stored every
   challenge for 5 minutes, rebuilding the whole dict on each call. Now at most 10,000 are kept (oldest first) and
   each call is O(1).
3. **The limiter leaked memory.** Looking a key up created an entry, and aged-out keys stayed. Anyone trying many
   names grew it for ever. It now holds only keys with a failure inside the window.
4. **Expired session rows were never deleted.** Starting a session now removes the expired ones.

## Left alone, on purpose

- **Lockout by name.** Ten bad guesses lock a name for 15 minutes, so someone can lock out a known player. This is
  the usual trade against guessing; the delay is short and a passkey sign-in still works.
- **Fixed 30-day session**, no sliding renewal and no "sign out everywhere". There is no password-change route yet,
  so there is nothing to revoke sessions on.
- **Requests with no `Origin` and no `Sec-Fetch-Site` pass `same_origin`.** They are not from a browser page (see
  "Cross-site requests" below).
- `_secure()` trusts `X-Forwarded-Proto` from any client. The worst a liar gets is a `Secure` cookie on HTTP, which
  then does not come back.

## The client address behind Caddy (`karaoke-security-proxy-client-address`)

Behind Caddy every request reaches the app from the proxy, so the per-address limit was one shared bucket: ten failed
sign-ins by anyone locked every player out. Now:

- `ops/Caddyfile` sets `X-Forwarded-For` to the connection's own address (`header_up X-Forwarded-For {remote_host}`),
  replacing anything the client sent.
- `main.uvicorn_options()` starts uvicorn with `proxy_headers` on and `forwarded_allow_ips` set to `TRUSTED_PROXIES`:
  a comma-separated list of addresses or networks. Only a connection from one of them may say who the client is;
  anyone else's `X-Forwarded-For` is ignored, so a forged address neither dodges the limit nor aims it at someone.
- `TRUSTED_PROXIES` defaults to `172.16.0.0/12`, Docker's bridge networks, where Caddy reaches the app. It leaves out
  `192.168.0.0/16` so a phone on a typical home LAN that opens the published port directly is not trusted. If your
  LAN or compose network is different, set it to Caddy's address or network. An empty list or `*` stops the app
  starting.
- Connections that do not come through Caddy (the player on `http://host:8000`) are limited by their own address as
  before.

## Sign-up rate limit (`karaoke-security-signup-rate-limit`)

`POST /api/v1/players` is open by design (nobody has an account yet), so it is limited per client address with the shared
limiter (`rate_limit.py`, bucket `sign-up`), behind `same_origin` so a cross-site request does not use up the allowance.

- The setting is `RATE_LIMIT_SIGN_UP`, default 10 accounts per address per `RATE_LIMIT_WINDOW_SECONDS` (60 s): a table of
  friends signing up on their phones, not a script filling the database with names.
- Past it the answer is 429 with `Retry-After`. The address is the real client's behind Caddy (see below).
- Tests (`test_rate_limit_routes.py`): just under and one over, two addresses limited separately, the default and the
  environment variable, cross-site sign-ups not counted.
- To keep the module graph acyclic (`rate_limit` needs `address_key` and `same_origin`, and `players_routes` now needs
  `rate_limit`), those two moved to `client_guards.py`; `players_routes` still re-exports them.

## Deleting an account (`karaoke-security-account-deletion`)

A signed-in player can delete their own account, from the account page ("Delete my account", with a plain warning, a
password field and a tick box) or the API. Every route needs a session and `same_origin`, and is in the route inventory
(`test_security_api_auth.py`).

| Route | Proof it asks for |
| --- | --- |
| `DELETE /api/v1/me` `{password, code?}` | The password again, plus the authenticator code when the app is on (403 `code_required` without it, as sign-in answers 401) |
| `POST /api/v1/me/delete/options`, then `POST /api/v1/me/delete/passkey` `{credential}` | A fresh passkey answer: the challenge is single-use, made for deleting (a sign-in answer cannot be reused), names only the player's own passkeys and asks for user verification |

- A wrong password or code (and a wrong passkey answer) counts against the same failure limiter as sign-in, by name and
  address, so a borrowed signed-in screen cannot be used to guess the password: over the limit the answer is 429 with
  `Retry-After`, even for the right password.
- What goes, in this order: recordings (`RecordingStore.delete_all`), pitch traces (`PitchTraceStore.delete_all_for`),
  scores (`Performances.delete_all`), then the account row, whose foreign keys remove the sessions, the passkeys and the
  authenticator. The account goes last so a failing store leaves the player able to try again. The response is 204 and
  clears the session cookie.
- Tests (`test_account_deletion.py`, real Postgres and MinIO): nothing of the player's is left in any table or either
  private bucket and another player's rows and objects are untouched; wrong or missing proof deletes nothing; the
  authenticator code, the rate limit, a passkey (and another player's passkey or a sign-in challenge being refused) and
  the session/same-origin guards. Page tests: `frontend/tests/account-page-delete.test.ts`, `account.test.ts`.
- Not covered: nothing of the player is kept in the catalog (songs are shared), and a copy of the data in a backup of
  the database or MinIO outlives the deletion until that backup is rotated.

## Second-factor sessions and the host role (`karaoke-players-host-role`)

Each session now records whether it was started with a second factor (`player_sessions.second_factor`, migration
0007): true for a password sign-in that checked the authenticator code, and for a passkey sign-in; false for a password
alone and for the session made at sign-up. Only such a session carries a host's powers, and only while the player is a
host and still has an authenticator app or a passkey. See [hosts.md](hosts.md).

## Gaps outside the files I own (beads, not fixes)

- `karaoke-security-totp-attempt-limit` (P3): authenticator-code confirm/remove attempts for a signed-in player are
  not limited (sign-in codes are).

## Cross-site requests (`karaoke-security-csrf-no-origin`, `karaoke-security-music-enrich-csrf`)

`same_origin` (`players_routes.py`) guards every state-changing route a page can call. It refuses (403) a request when:

- `Origin` names another host than the `Host` header, or is `null` (a sandboxed page or a cross-origin redirect), or
- `Sec-Fetch-Site` is `cross-site`.

It lets through `Sec-Fetch-Site` of `same-origin`, `same-site` and `none` (typed address, bookmark), and a request with
neither header (curl, scripts, the batch runner, tests): that is not a browser page, so it cannot be forged by one.
`SameSite=Lax` cookies are the first defence; this is the second, and covers a request that carries no usable `Origin`.

`POST /api/v1/music/enrich` now depends on it too, so a page a guest visits cannot start LRCLIB / MusicBrainz lookups.
`tests/test_security_csrf.py` walks every route with `same_origin` among its dependencies and checks each refuses
`Sec-Fetch-Site: cross-site`, so a new state-changing route only needs the dependency to be covered.

Not covered: `same-site` is allowed, so a page on a sibling host of the same site (another port counts) can still send
a request; the API key and session cookie rules are what stop that being useful.
