# Phone rooms and the WebSocket: audit and fixes

Bead `karaoke-security-phone-rooms-websocket`, part of the security sweep (`karaoke-security-sweep`).
Code: `karaoke_app/phone_routes.py`. Tests: `karaoke_app/tests/test_phone.py`.

A room joins the TV's player page and a guest's phone. `POST /api/v1/phone/rooms` opens one; the phone then opens
`WS /api/v1/phone/rooms/{code}/ws?role=player|phone&token=...`. The server only relays: signalling text (JSON) both ways,
and audio chunks (binary, the fallback when WebRTC cannot connect) from the phone to the player.
The player works the singer's pitch out from the audio it receives; **no message carries a pitch**.

## What was checked, and the result

| Question | Result |
| --- | --- |
| Room code entropy | `secrets.token_urlsafe(6)`: 8 characters, 48 bits. The code only names the room; the tokens are the secret. No change. |
| Token entropy and comparison | Each side has its own `secrets.token_urlsafe(24)` (192 bits). The upgrade needs **both** the code (room) and the token for the claimed role, compared with `secrets.compare_digest`. No change. |
| Who may join | Anyone holding the room's phone token: it is in the QR code (in the `#` fragment, so it never reaches a log or a Referer). Anyone holding the player token: only the page that opened the room. See "A second phone" below. |
| Expiry | Fixed: a room used to live a flat six hours even when empty. It now ends after 30 minutes with nobody in it (`IDLE_MINUTES`), and at six hours (`ROOM_HOURS`) even while connected: the next frame closes the connection with 4404. At most 200 rooms exist (`MAX_ROOMS`); the oldest goes first. |
| `Origin` on the upgrade | Fixed: a browser sends no CORS check for a WebSocket, so a page on another site could join with a stolen token. An upgrade whose `Origin` is `null` or whose host is not the request's `Host` is refused with 4403, before the room is looked up. No `Origin` (an app or script) passes, like `same_origin` for HTTP. The check is `client_guards.is_cross_origin`, shared with `same_origin`. |
| Per message | Fixed: a frame over `MAX_FRAME_BYTES` (256 KiB, counted in bytes) used to be dropped without a word. It now closes the connection with 1009 (message too big). |
| Per connection | Fixed: nothing limited frame rate. A connection may send `MAX_MESSAGES_PER_SECOND` (100) frames and `MAX_BYTES_PER_SECOND` (1 MiB) in any second; past that it is closed with 4429. Real traffic is far below this: a few signalling messages and small audio chunks. |
| Per room | At most one connection per side, so two in all. A second connection on a side replaces the first (see below). |
| Per address | Fixed: join attempts (right or wrong) are counted per client address, `JOIN_ATTEMPTS_PER_WINDOW` (60) per `RATE_LIMIT_WINDOW_SECONDS`; past that even a correct token gets 4429. Opening rooms was already limited (#202). |
| What's logged | The phone routes log nothing. uvicorn's access log did write the whole upgrade URL, `?token=` included: now redacted (see `logging-and-pii.md`). |

Close codes: 4400 bad message, 4401 wrong token, 4403 other site, 4404 no such room or ended, 4409 replaced,
4429 too fast, 1009 too big.

## What a rogue client can do to a running song

A rogue **phone** is anyone who scanned the QR code (or saw the TV).

- **Forged pitch:** nothing to forge. The phone sends audio and signalling, and the player computes pitch itself. A rogue
  phone can sing, play a recording or send silence: that is the audio path working as intended. It cannot send a
  score or a pitch.
- **Forged messages:** fixed. The relay used to forward any text. Each side may now send only the types its page
  sends (`SIGNALS`; phone: `offer`, `answer`, `candidate`, `record`; player: `offer`, `answer`, `candidate`,
  `record-state`), as JSON objects. Anything else closes the connection with 4400. A phone can no longer send the player
  a `record-state`, nor the player a `record`.
- **Floods:** a flood of frames, or of huge ones, is cut off (1009, 4429), and the other side is told the peer left.
- **Binary to the phone:** the player's binary frames were already dropped; they still are.
- **A second phone taking over:** *not fixed, by design, recorded as a follow-up.* A phone that joins again replaces the
  first, because a phone that reloads or loses signal reconnects before the server notices the old connection is dead.
  The cost is that anyone with the phone token (the QR code) can take the phone's place. The player is told
  (`peer joined`), the old phone is closed (4409), and the guest sees "Phone disconnected. Scan again". They cannot read
  the player's pitch or score, cannot change a song and cannot reach another room. They can send audio in place of the
  singer's. The fix that keeps reconnects working is a resume secret the first phone holds
  (bead `karaoke-security-phone-takeover-resume`).
- **Filling the room table:** one address can open 60 rooms a minute, so it can push the 200-room cap and evict other
  guests' rooms (bead `karaoke-security-phone-room-quota`).

## Settings

The limits are constants in `phone_routes.py` (no setting reads them yet): `ROOM_HOURS`, `IDLE_MINUTES`, `MAX_ROOMS`,
`MAX_FRAME_BYTES`, `MAX_MESSAGES_PER_SECOND`, `MAX_BYTES_PER_SECOND`, `JOIN_ATTEMPTS_PER_WINDOW`
(`karaoke-security-phone-limits-settings`).
