# Recording share links

Bead `karaoke-video-share-link`, under the video epic (`karaoke-video`).
Goal: a player can let someone watch one of their recordings by sending a private link, which they can revoke and which
may expire, without making the recording public or revealing anything else about them.

Code: `karaoke_app/shares.py` (the store), `karaoke_app/shares_routes.py` (the routes), `frontend/watch.html` with
`frontend/js/watch-page.ts` (the viewer) and the Share panel on `frontend/recordings.html`.
Tests: `karaoke_app/tests/test_shares.py`, `test_share_routes.py`, `test_rate_limit_routes.py`, the share test in
`test_real_services.py` (real MinIO), `frontend/tests/watch-page*.test.ts`, `recordings-page-share*.test.ts`, and the
viewer step of `frontend/e2e/specs/page-sweep.spec.mjs` (real stack, under the page policy).

## The token

- Made by `secrets.token_urlsafe(32)`: 256 random bits, 43 URL-safe characters.
- Shown to the owner **once**, in the answer to `POST /api/v1/recordings/{id}/shares`. Listing a recording's links never
  shows a token.
- Only its SHA-256 is kept: the share is the object `share.{sha256 hex}.json` in the recordings bucket, holding the share's
  id, the owner's id, the recording's id, when it was made and when it expires. Someone who reads the bucket cannot turn
  it back into a working link. A plain hash (no salt or slow hash) is enough because the token is 256 random bits, not
  something a person chose.
- A lookup first checks the token's shape (43 URL-safe characters) and asks storage nothing for anything else.

## The link

`https://<game>/watch.html#<token>`. The token is in the **fragment**, which browsers never send to a server, so it does
not reach Caddy's or the app's access logs when the page is opened, nor a `Referer`. The page then calls the share
routes with the token in the path (`/api/v1/shared/{token}` and `/media`), so those two requests do carry it: keep access
logs of `/api/v1/shared/` private, as for any secret URL. The viewer sends no cookies (`credentials: "omit"`), sets
`<meta name="referrer" content="no-referrer">` and `noindex`.

## Routes

| Route | Who | What |
| --- | --- | --- |
| `POST /api/v1/recordings/{id}/shares` | the owner, same-origin | `{"expires_in_days": 1-365 or null}`; 201 with the share, the token and the viewer's path. Another player's recording is 404 |
| `GET /api/v1/recordings/{id}/shares` | the owner | that recording's live links, without tokens |
| `DELETE /api/v1/shares/{share_id}` | the owner, same-origin | revokes one link (deletes its object); 404 for anyone else's |
| `GET /api/v1/shared/{token}` | anyone with the token | the recording's kind, type and date only: no owner, no ids, no song |
| `GET /api/v1/shared/{token}/media` | anyone with the token | the recording's bytes, Range supported |

An unknown, malformed, expired or revoked token, and a link whose recording was deleted, all get the same 404. The two
open routes are in the route inventory as `open` (`karaoke_app/tests/test_security_api_auth.py`): the token is the
credential.

## Rate limit

Both open routes share one allowance per client address: `RATE_LIMIT_SHARED_VIEWS` per `RATE_LIMIT_WINDOW_SECONDS`
(default 300 per 60 s; a video plays as several Range requests), then 429 with `Retry-After`. Guessing a 256-bit token is
hopeless anyway; the limit stops a flood of lookups against storage. They are not same-origin: a link opened from a
chat app arrives from elsewhere.

## Expiry and revocation

- An expired share is treated as gone at once. Its object stays until the owner revokes it, or until the recording or
  the account is deleted.
- Revoking deletes the object, so the link stops working on the next request.
- Deleting a recording (`DELETE /api/v1/recordings/{id}`) deletes every share object of that recording too. Deleting
  all of one's recordings (`DELETE /api/v1/me/recordings`) or the account (by password or passkey) deletes every share
  object of the player's.
  - The share objects go after the recordings, so a link already finds no recording while they are being removed.
  - For the account, they go before the account itself, so a failure part-way leaves the player able to try again.
  - Other players' shares are never touched. `ShareStore.revoke_all` picks shares by the owner recorded in each one.
