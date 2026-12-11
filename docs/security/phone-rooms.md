# Phone rooms and the WebSocket: audit and fixes

Bead `karaoke-security-phone-rooms-websocket`, part of the security sweep (`karaoke-security-sweep`).
Code: `karaoke_app/phone_routes.py` (limits in `karaoke_app/settings.py`). Tests: `karaoke_app/tests/test_phone.py`,
`frontend/tests/phone-resume.test.ts`. The three follow-ups the audit left (a per-address room quota, takeover protection
for the phone side, settings for the limits) are done: see below.

A room joins the TV's player page and a guest's phone. `POST /api/v1/phone/rooms` opens one; the phone then opens
`WS /api/v1/phone/rooms/{code}/ws?role=player|phone&token=...[&resume=...][&release=1]`. The server only relays: signalling text (JSON) both ways,
and audio chunks (binary, the fallback when WebRTC cannot connect) from the phone to the player.
`GET /api/v1/phone/rooms` lists the live rooms for a host or the API key: code, age, time left and which sides are
connected, never a token or the resume secret.
The player works the singer's pitch out from the audio it receives; **no message carries a pitch**.

On the TV page (`tv.html`) one room serves the whole night: the first turn's player opens it and hands it to the page,
and each later turn's player joins it with the same player token (a second player connection replaces the first, as
below). The singer's phone stays in the room between turns, holding its resume secret, so nobody scans mid-song. When
the room has ended (idle, the six-hour cap, a restarted server: 4404), the next player opens a fresh one. Fewer rooms
also means less of the per-address room cap is used.

When a turn's singers are not the last turn's, its player joins with `release=1`. The server then drops the room's
resume secret and closes the live phone with 4410, before it accepts anyone else, so the new singer's scan is admitted
and the last singer's phone cannot take the room back with its old secret. The released phone stops its microphone
and camera and says the singer's turn is over. Only the player can release (it alone holds the player token); a
phone's `release` is ignored. The same singer's next turn joins without it, and the phone stays.

## What was checked, and the result

| Question | Result |
| --- | --- |
| Room code entropy | `secrets.token_urlsafe(6)`: 8 characters, 48 bits. The code only names the room; the tokens are the secret. No change. |
| Token entropy and comparison | Each side has its own `secrets.token_urlsafe(24)` (192 bits). The upgrade needs **both** the code (room) and the token for the claimed role, compared with `secrets.compare_digest`. No change. |
| Who may join | Anyone holding the room's phone token: it is in the QR code (in the `#` fragment, so it never reaches a log or a Referer). Anyone holding the player token: only the page that opened the room. A second phone is refused while the first is live: see "A second phone taking over" below. |
| Expiry | Fixed: a room used to live a flat six hours even when empty. It now ends after 30 minutes with nobody in it (`PHONE_IDLE_MINUTES`), and at six hours (`PHONE_ROOM_HOURS`) even while connected: the next frame closes the connection with 4404. At most 200 rooms exist (`PHONE_MAX_ROOMS`); the stalest goes first (used longest ago, a room with someone connected only after every empty one, so the TV's room kept all night survives), and no address holds more than 20 (see "Per address"). |
| `Origin` on the upgrade | Fixed: a browser sends no CORS check for a WebSocket, so a page on another site could join with a stolen token. An upgrade whose `Origin` is `null` or whose host is not the request's `Host` is refused with 4403, before the room is looked up. No `Origin` (an app or script) passes, like `same_origin` for HTTP. The check is `client_guards.is_cross_origin`, shared with `same_origin`. |
| Per message | Fixed: a frame over `PHONE_MAX_FRAME_BYTES` (256 KiB, counted in bytes) used to be dropped without a word. It now closes the connection with 1009 (message too big). |
| Per connection | Fixed: nothing limited frame rate. A connection may send `PHONE_MAX_MESSAGES_PER_SECOND` (100) frames and `PHONE_MAX_BYTES_PER_SECOND` (1 MiB) in any second; past that it is closed with 4429. Real traffic is far below this: a few signalling messages and small audio chunks. |
| Per room | One player and at most `PHONE_MAX_SEATS` phones (2 by default; a player that makes one call joins with `seats=1`), each in its own seat with its own resume secret; at most two have their mic on. A second *player* connection replaces the first. A phone that would be one too many is refused (4423) unless it shows a seat's resume secret (see below). A phone that left keeps its seat, and its mic, from other phones for `PHONE_SEAT_GRACE_SECONDS`. A phone's name counts as an account's only from its session cookie. |
| Per address | Fixed: join attempts (right or wrong) are counted per client address, `PHONE_JOIN_ATTEMPTS_PER_WINDOW` (60) per `RATE_LIMIT_WINDOW_SECONDS`; past that even a correct token gets 4429. Opening rooms was already limited (#202). Live rooms are capped too: fixed, an address holds at most `PHONE_MAX_ROOMS_PER_ADDRESS` (20) rooms and opening another ends its own stalest, so it can no longer push other guests' rooms out of the table (it used to be able to reach the 200-room cap in four minutes). |
| What's logged | The phone routes log only a count when the player reports a stalled or recovered stream (no room code, token or address). uvicorn's access log did write the whole upgrade URL, `?token=` included: now redacted (see `logging-and-pii.md`). |

Close codes: 4400 bad message, 4401 wrong token, 4403 other site, 4404 no such room or ended, 4409 replaced,
4410 released for the next singer, 4423 a phone is already in the room, 4429 too fast, 1009 too big.
A browser sees a close code only on a socket that opened: an upgrade closed before it is accepted reaches the page as
an HTTP 403 and code 1006. So the refusals the pages explain (4401, 4404 and 4423, in `frontend/js/phone.ts`) accept
the upgrade and close it at once with the code, before the socket joins the room or anything is sent on it. The others
(4403 other site, 4429 too fast) are refused at the upgrade. Accepting a wrong token's upgrade tells its sender that the
room code exists; the code is only a name, the token (192 bits) is the secret, and joins are throttled per address.

## What a rogue client can do to a running song

A rogue **phone** is anyone who scanned the QR code (or saw the TV).

- **Forged pitch:** nothing to forge. The phone sends audio and signalling, and the player computes pitch itself. A rogue
  phone can sing, play a recording or send silence: that is the audio path working as intended. It cannot send a
  score or a pitch.
- **Forged messages:** fixed. The relay used to forward any text. Each side may now send only the types its page
  sends (`SIGNALS`; phone: `offer`, `answer`, `candidate`, `record`, `seat`; player: `offer`, `answer`, `candidate`,
  `record-state`, `stall`, `recovered`), as JSON objects. Anything else closes the connection with 4400. A phone can no longer send the player
  a `record-state`, nor the player a `record`.
- **Floods:** a flood of frames, or of huge ones, is cut off (1009, 4429), and the other side is told the peer left.
- **Binary to the phone:** the player's binary frames were already dropped; they still are.
- **A second phone taking over:** fixed. The first phone to join is sent a **resume secret** (192 bits, its first
  message, `{"type":"resume","secret":...}`). The phone page keeps it in `sessionStorage`, per room, and shows it
  (`&resume=`) when it joins again, so a reload or a dropped connection still gets back in. A phone that joins while
  the first is live without that secret is closed with 4423 before it joins the room: the player is not told, the first
  phone is untouched, and the new phone's page says another phone is already connected. A phone that shows the secret
  replaces its own old connection (4409), which is how a reconnect gets in before the server notices the old one died.
  A phone that has gone keeps its seat for `PHONE_SEAT_GRACE_SECONDS`: a scan without its secret is still refused.
  *What remains:* after that grace period, a fresh scan is admitted and gets a new secret, so someone with the QR code
  can take the place of a phone that stayed away. That is the price of letting a guest whose browser lost its storage back in. It still does
  not reach the player's pitch or score, another room or any song: it can only send audio in the singer's place.
- **Signing in from the TV's code (decided: no impersonation).** A join code never signs anyone in. It opens the phone
  page in the room with the sign-in box showing, and the person proves who they are on their own phone (passkey, or
  password and authenticator code). `POST /api/v1/phone/rooms/{code}/join-code`, which only the room's player can call
  (its token in the body), may add a `singer` name to the link's fragment: it fills in the name field and nothing else.
  No route lets a host sign in as, or for, another player.
- **Filling the room table:** fixed by the per-address quota above. An address that keeps opening rooms only loses its
  own stalest room, never another address's.

## Settings

Every limit is an environment setting read in `karaoke_app/settings.py`, with the defaults the audit chose. Set it in
`.env` or the compose environment of the `karaoke_app` service; a change needs a restart (rooms are in memory).

| Setting | Default | Limit |
| --- | --- | --- |
| `PHONE_ROOM_HOURS` | 6 | A room ends this long after it opened, even while connected. |
| `PHONE_IDLE_MINUTES` | 30 | A room with nobody in it ends after this long. |
| `PHONE_MAX_ROOMS` | 200 | Live rooms in all; the stalest goes first, connected rooms last. |
| `PHONE_MAX_ROOMS_PER_ADDRESS` | 20 | Live rooms one address holds; its own stalest goes first. |
| `PHONE_MAX_FRAME_BYTES` | 262144 | A larger frame closes the connection (1009). |
| `PHONE_MAX_MESSAGES_PER_SECOND` | 100 | Frames per connection per second (4429 past it). |
| `PHONE_MAX_BYTES_PER_SECOND` | 1048576 | Bytes per connection per second (4429 past it). |
| `PHONE_JOIN_ATTEMPTS_PER_WINDOW` | 60 | WebSocket joins per address per `RATE_LIMIT_WINDOW_SECONDS` (4429 past it). |
| `PHONE_MAX_SEATS` | 2 | Phones in one room at once (4423 past it). |
| `PHONE_SEAT_GRACE_SECONDS` | 60 | A phone that left keeps its seat from other phones this long. |

A room reads `PHONE_ROOM_HOURS` and `PHONE_IDLE_MINUTES` when it opens, a connection reads the frame and rate limits when
it joins, and the room table reads the room counts each time a room opens. Opening rooms is limited separately by
`RATE_LIMIT_PHONE_ROOMS` (`api-auth.md`).
