# Recordings, pitch traces and performances: who can see and delete them

Beads `karaoke-security-recordings-and-traces-privacy`, `karaoke-security-ascii-ids` and `karaoke-security-song-id-anchor`,
part of the security sweep (`karaoke-security-sweep`).
Goal: a singer's recordings, pitch traces and performances can be read, listed and deleted only by that singer (and by the
API key, where it applies), and every id is checked strictly before it reaches an object key or a log.
Each rule below has a test in `karaoke_app/tests/test_security_privacy.py`, on a real MinIO and a real Postgres
(`shared/testing/servers.py`) with two players on one app.

"Signed in" means a valid session cookie (`PlayerDep`). Every route that changes something also needs a same-origin
request (`same_origin`: a browser request from another site is 403).

## Recordings (MinIO, `recordings` bucket)

Objects: `{player_id}.{recording_id}.media` (the take) and `{player_id}.{recording_id}.json` (its details). The key starts
with the owner's id, so no route can reach another player's object by naming an id.

| Route | Who | What |
| --- | --- | --- |
| `POST /api/v1/recordings` | signed in | saves a take under the caller's id; size capped (`MAX_UPLOAD_MB`), `audio/*` or `video/*` only |
| `POST /api/v1/queue/{entry_id}/recording` | a TV with a host signed in (same-origin, rate-limited) | saves the video of a sung turn under the id of the turn's account, never the caller's; only a turn a signed-in player queued for themself, once, within a day, `video/*` only |
| `GET /api/v1/me/recordings[?song_id=]` | signed in | lists the caller's takes only (`RecordingStore.list_for` matches the caller's key prefix) |
| `GET /api/v1/recordings/{id}` | the owner | the take's bytes; another player's id, or any id that is not 32 lower-case hex digits, is 404, the same as a missing one |
| `DELETE /api/v1/recordings/{id}` | the owner | deletes one take (media, then details); 404 for anyone else's |
| `DELETE /api/v1/me/recordings` | signed in | deletes all of the caller's takes (`{"deleted": n}`) |

The API key has **no** route to recordings: the coordinator cannot list or fetch a take. Nothing is public. The one way
anyone else can play a take is a share link its owner made, which the owner can revoke
([recording-share-links.md](recording-share-links.md)).

## Pitch traces (MinIO, `pitch-traces` bucket)

What the pitch detector saw, frame by frame: pitch and loudness of the singer's voice over time (not the audio itself).
Objects: `{trace_id}.trace.json` and `{trace_id}.info.json`. The info now holds `player_id`, the uploader.
A trace saved before owners were kept has `player_id: null`: only the API key can reach it, and the age cap removes it.

| Route | Who | What |
| --- | --- | --- |
| `POST /api/v1/debug/pitch-traces` | signed in | uploads a trace (JSON, `PITCH_TRACE_MAX_BYTES`); stored with the caller's id |
| `GET /api/v1/me/pitch-traces` | signed in | the caller's own traces, newest first |
| `GET /api/v1/me/pitch-traces/{id}` | the owner | one trace's JSON; someone else's is 404 |
| `DELETE /api/v1/me/pitch-traces/{id}` | the owner | deletes one; 404 for anyone else's |
| `DELETE /api/v1/me/pitch-traces` | signed in | deletes all of the caller's traces (`{"deleted": n}`) |
| `GET /api/v1/debug/pitch-traces` | API key | lists every trace, with the owner's id |
| `GET`/`DELETE /api/v1/debug/pitch-traces/{id}` | API key | fetches or deletes any trace |

The API-key routes are for the coordinator's debugging; a player's session cookie does not open them (401). Nothing is public.

## Performances (Postgres, `performances` table)

| Route | Who | What |
| --- | --- | --- |
| `POST /api/v1/performances` | signed in | records the caller's score |
| `POST /api/v1/guest-performances` | anyone (same origin) | records a guest's score under a name; kept with only the SHA-256 of the guest's token, off every board until claimed |
| `POST /api/v1/me/claim` | signed in | moves the guest's scores (the ones under the token) to the caller |
| `GET /api/v1/me/performances` | signed in | the caller's own latest results, with their `details` |
| `DELETE /api/v1/me/performances/{id}` | the owner | deletes one result; someone else's, or an id that is not a UUID, is 404 |
| `DELETE /api/v1/me/performances` | signed in | deletes all of the caller's results (`{"deleted": n}`) |
| `GET /api/v1/songs/{id}/leaderboard` | **public** | each player's best score on the song: `player_id`, name, score and time only; never `details` or lesser scores |

The leaderboard is public on purpose (it is a scoreboard): a player's name, id and best score are visible to anyone who
can reach the server. A deleted score leaves the board. Guest scores that nobody claims stay hidden (`player_id` is null).

## Are the buckets private?

Yes. No bucket policy is set anywhere (compose creates none; the app creates buckets with MinIO's default, which is
private). A test sends unsigned requests to the real MinIO for a trace, a take and the bucket listing and gets 403 for each.
The remaining exposure is the network one, not the policy: compose publishes MinIO's port 9000 (and console 9001) on the
host's interfaces by default. That file belongs to the container work, so it is raised as `karaoke-security-minio-host-port`.

## Ids

| Id | Rule | Where |
| --- | --- | --- |
| `trace_id`, `recording_id` | exactly 32 lower-case ASCII hex digits (`ids.is_hex_id`, a `fullmatch`). `str.isalnum()` also accepted a superscript two or an Arabic-Indic digit, which then reached object keys and logs. A bad id never reaches storage (a spy storage test shows no call is made). | `PitchTraceStore`, `RecordingStore.get_info` (and so `get_media`/`delete` routes) |
| song id (`SONG_ID_PATTERN`) | anchored with `\A` and `\Z`. It ended in `$`, which matches before a trailing newline: `StoredSong` used `.match()`, and `Field(pattern=SONG_ID_PATTERN)` / `Query(pattern=...)` run a compiled pattern under Python `re`, so `POST /api/v1/recordings?song_id=<uuid>%0A` was 201 and stored the newline. The bead thought the `Field` uses were unaffected; a test showed they were not. `StoredSong` also uses `fullmatch` now. | `shared/schemas/song_package.py`, and so `performances_routes`, `recordings_routes`, `ratings`, `queue_routes` |

Other `SONG_ID_PATTERN.match(...)` uses outside the files this bead owns: `karaoke_app/tests/test_ingest.py:69` (a test, on an id the
server made). `karaoke_app/api.py:169` already uses `fullmatch`.
`GET /api/v1/songs/{id}/leaderboard` takes its path id through `uuid.UUID(...)`, which also accepts forms such as braces or
`urn:uuid:`; it only ever reads, so the effect is the same 200 or 404 for the same song.

## How long data is kept

| Data | Kept |
| --- | --- |
| Pitch traces | at most `PITCH_TRACE_MAX_COUNT` (default 200) newest, none older than `PITCH_TRACE_MAX_AGE_DAYS` (default 7), pruned on every upload; or until the singer deletes them |
| Recordings | **forever**, until the singer deletes them. No cap per singer, no age limit. |
| Performances | **forever**, until the singer deletes them, or their account goes (the table cascades from `players`) |
| Unclaimed guest scores | **forever** (nothing expires `player_id IS NULL` rows) |

A retention policy for recordings, performances and unclaimed guest scores is a decision for the owner (how long, what size
budget), not something to invent here: raised as `karaoke-security-retention-policy`.

## How a player deletes all their own data

Three calls, each answering `{"deleted": n}`, from a signed-in browser on the game's own origin:

```
DELETE /api/v1/me/recordings
DELETE /api/v1/me/pitch-traces
DELETE /api/v1/me/performances
```

A player can also delete the account itself (`karaoke-security-account-deletion`): `DELETE /api/v1/me` (password, plus the
authenticator code when the app is on) or `POST /api/v1/me/delete/passkey` (a passkey answer). It runs each store's own
delete-all, so nothing is left orphaned in MinIO, where nothing cascades: `RecordingStore.delete_all` (the take and its
info; video takes too once they land, through the same call), `PitchTraceStore.delete_all_for`, then
`Performances.delete_all`, and only then the account row, whose foreign keys remove sessions, passkeys and the
authenticator. `test_account_deletion.py` checks on real Postgres and MinIO that no table row and no object in either
bucket is the deleted player's afterwards, and that another player's data is unchanged. Details: `sessions-passkeys.md`.

Gaps, raised as beads:

* The player page has no buttons for the three delete-all calls yet (`karaoke-privacy-delete-my-data-ui`). The account page
  has "Delete my account", which removes all of it at once.
