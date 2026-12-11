# Release notes

## Unreleased

* The party screen is now `player.html?mode=party`; `tv.html` still works and goes there, keeping its address options.
* The lyrics can be drawn larger and in higher contrast (Settings on the player), a choice kept on each device.
* When another phone takes a turn over mid-song, the new singer's score starts from nothing (the song carries on).
* The TV can show a code for a named singer's phone: pick a name from the turns, and the phone opens with it filled in (the person still signs in on their phone).
* Two phones can sing a turn on the TV, each with their own line and score: a duet, or a second singer joining mid-song.
* Opening the player with no song goes to the library, which lists the songs and runs the night's queue.
* A song queued from a signed-in phone is sung by that phone's singer unless you change the name.
* **Join as duet** on a phone joins the song being sung as its second singer, for a short while after it starts.
* An administrator sets the AcoustID key on the Admin page; it is stored encrypted and never shown again.
  `ACOUSTID_KEY` in `.env` still applies when none is stored.

## 0.4.0 (2026-12-11)

One place to find, queue and sing; one playing page with solo and party modes; and phones that sign in and pick their
microphone, with the groundwork laid for two singers at a time. Administrators get an Admin page and can make new accounts wait
for approval. **Read "Upgrading from 0.3.0" at the end of this section.**

### Find, sing and queue from the library

* The library is the place to start a night: a ready song offers **Sing now** and **Add to queue**, and **tonight's
  queue** sits beside the list, kept live, with **Who sings?**, **Fair rotation** and a **Start the first turn** /
  **Next turn** button. Whoever queued a turn, or a host, can move or remove it.
* A **Music folders** panel on the library adds, rescans and removes your music folders.
* Every page's header shows **Library**, **Play** and **Account** from the moment it loads.
* The library can be sorted by newest, title or artist, and shows each rated song's difficulty stars.
* A ticked song in the library stays ticked, with the keyboard's focus, when the list refreshes.

### Phones: signing in, a microphone of your choice, and two singers

* The phone page asks you to sign in before it joins (a passkey, a password with its code, or carry on as a guest), and
  signing in claims the scores that phone made as a guest. It offers the singers who signed in on that phone before;
  a tap fills in the name, and the password or passkey is still needed.
* The phone page lists its microphones, prefers a clip-on or wired mic over a Bluetooth headset, remembers your choice,
  and keeps it after the phone has been in the background. The microphone can be changed mid-song.
* Groundwork for two singers, not yet switched on: rooms give each phone its own seat (name, microphone and camera,
  kept while it reconnects), the player can draw and score a second singer in their own colour, and the server can
  make a join link that fills in a singer's name (no password or session in it). A room still takes one phone in this
  release (`PHONE_MAX_SEATS` defaults to 1); the TV side comes next.

### Administrators, sign-up approval and an Admin page

* A new role above hosts: `host_cli promote-admin <name>` (and `demote-admin`). The **Admin** page lists every account
  and approves or refuses, disables or enables, makes or removes a host, resets a password, removes a lost second factor
  and deletes accounts; each action goes into the host audit log.
* `SIGN_UP=approval` in `.env` makes new accounts wait for an administrator. The default, `open`, is as before.
* Players can change their password (`POST /api/v1/me/password`), and must after an administrator resets it.
* Database migration 0014 adds the columns; existing accounts stay approved.

* On the TV, the singer's phone stays connected from song to song: the TV screen holds the call, not the song's player.
* Lyric lines can be reached with Tab and looped with Enter or space (Shift for a range), as with a click.
* The player no longer shows singers the song id box or the "Try mock data" link (open it with `?debug=1` for them),
  and **Get word timing** shows only to a host.
* On the TV, the singer's video box sits at the top edge of the notes, over the ones already sung, instead of taking
  a column beside the song.
* The playing page has two modes with a switch between them: **Party mode** on the player opens the night's screen, and
  **Solo mode** on that screen opens the song on stage in the player. `player.html?mode=party` is the party screen too.
* On the TV, the phone's singer is now heard through the speakers: evened out, limited, and set with **Voice level**
  (kept on that device). Recorded performances use the same voice mix. If the room howls, turn the Voice level down.
* A keyboard or presenter's clicker at the TV works the song: left and right arrows jump 5 s, space plays and pauses.

### Find what's missing

* A host can press **Find what's missing** on the library page. It looks up every missing name, lyric, word timing,
  cover and album for the folder files and the songs in the game, one lookup at a time, in batches of 50 with a pause
  when there are more than 100 (`FIND_MISSING_BATCH`, `FIND_MISSING_PAUSE_SECONDS`).
* Every device sees the progress; a host can cancel and resume it, and it carries on after a restart. A failed lookup
  is tried again later and never recorded as "not found".
* Covers and albums found for folder files are shown and go into the game when the file is added.
* MusicBrainz, AcoustID and LRCLIB each have one request limit shared by every lookup.

### A phone gets back in without the QR code, and a frozen stream recovers by itself

* **Disconnect** now leaves the phone on its page with a **Reconnect** button, and a closed tab offers the same when
  `phone.html` is opened again: for half an hour the phone keeps its seat. A phone that left keeps that seat from other
  phones for a minute (`PHONE_SEAT_GRACE_SECONDS`); a new singer's turn frees it at once.
* When a phone's video or sound stops arriving for 4 seconds, both ends start the call again by themselves (and rejoin
  the room if that does not help). The TV says "Reconnecting to the phone..." and then "Phone is back."; the song keeps
  playing. The TV's own connection to the server is opened again too when it drops.
* A phone whose browser ended the microphone or camera in the background takes new ones when the page returns.
* The server log counts stalls and recoveries (no names, codes or addresses).

### Vocals, 5 s jumps and a livelier player

* **Vocals** is a button with its own level in the player's main controls, no longer inside More.
* **Back 5 s** and **Forward 5 s** buttons, and the left and right arrow keys, move the song for practice. A run that
  jumped shows its score as practice and goes on no leaderboard.
* For songs with timed lyrics, notes outside the sung lines (intros, solos, outros) are no longer drawn or scored. A
  lyric line is taken to be sung for at most 8 seconds (or a second a word), so a lyric file whose lines run on until
  the next one no longer scores the break inside a line.
* The intro is cued from the first frame of a song with a positive lyric offset.
* On the TV, the sidebar's notes wait until the song is over, so the join card stays on the screen.
* The **Background** picker is in the main controls, and "City at night" is the default scene. A saved choice is kept.

### A damaged MP3 is no longer cut short

* Separation and the notes decode the song with ffmpeg first, which skips frames it cannot read instead of stopping at
  them (a 4.7-minute MP3 once came out 7 seconds long and still completed). If a stem or the vocals still end more than
  3 seconds before the source, the song now fails with "The audio could not be read past 0:07: the file may be
  damaged" rather than completing.

### Phone microphones over http

* A TV or player page opened over plain `http://` now says up front that phone microphones need HTTPS (the browser has
  no audio worklet there, which showed as "Cannot read properties of undefined (reading 'addModule')"), and offers a
  "Switch to the secure address" link to the same page on the HTTPS address when the server has one.

### Music needs no setting

* Your `~/Music` folder is mounted read-only at `/music` by default, and the first-run guide and the "Your music" page
  pick folders inside it: no `.env` value is needed. `MUSIC_HOST_ROOT` (or the older `MUSIC_DIR`) only points the mount
  somewhere else. **If your songs lived in `data/music` and you set neither, set `MUSIC_DIR=./data/music`** (or move
  them). If `~/Music` does not exist, `make up` creates it as you; a bare `docker compose up` still starts, and Docker
  creates the folder empty and owned by root (run `mkdir -p ~/Music` first to keep it yours). A fresh clone on a
  machine with no Music folder now comes up with no manual step.
* Compose no longer registers the mounted folder by itself: nothing is scanned until a host picks folders in the app
  (`MUSIC_AUTO_ADD=1` in `.env` brings the old behaviour back).

### Ready to sing, and your music still to process

* The library has two tabs, **Ready to sing** and **Your music, not yet processed**, each with a count. Songs you pick
  from your music join a visible processing queue that survives a reload, and each finished song moves to Ready to
  sing on its own.

### Real names for "Track 01" files

* The library has a **Name unknown** filter for music files whose title or artist is a placeholder (`Track 01`,
  `AudioTrack 3`, `01 - Track 1`, `Unknown Artist`, or empty). A host can ask for candidate names: from the folder (a
  `.cue` or `.m3u` beside the file, the other files' tags, an "Artist - Album" folder name), and by the sound of the
  song with Chromaprint (`fpcalc`, now in the app image) and AcoustID, resolved through MusicBrainz. Set `ACOUSTID_KEY`
  in `.env` to turn the sound lookup on; without it only the folder suggestions appear.
* **Use this** keeps the chosen title and artist in the game's database; nothing changes without a host's choice.
* Optionally, **Also rename the file** renames it on disk (same folder, never over another file, with an audit-log entry
  and an Undo). It is off by default: it needs `MUSIC_READ_ONLY=false` in `.env`, which mounts your music folder read-write.
  Read the warning in [docs/storage.md](docs/storage.md#renaming-files-optional) first: other apps see the new name.

### Upgrading from 0.3.0

* **Back up first** (`pg_dump`, see docs/storage.md). Two database migrations, 0014 (administrators and sign-up
  approval) and 0015 (find what's missing), run by themselves when the API starts; existing accounts stay approved.
* **Music:** your `~/Music` folder is now mounted by default. If your songs lived in `data/music` and you set neither
  `MUSIC_HOST_ROOT` nor `MUSIC_DIR`, set `MUSIC_DIR=./data/music`. Folders are no longer scanned until a host picks them
  (`MUSIC_AUTO_ADD=1` brings the old behaviour back).
* **Administrators:** make yourself one with `host_cli promote-admin <name>` to see the Admin page. `SIGN_UP` stays
  `open` unless you set `SIGN_UP=approval`.
* Then `docker compose --profile https up -d --build` (leave out `--profile https` if you don't use it).

## 0.3.0 (2026-12-08)

Your own music collection is now the way in: point the game at your music folders, and the library on the home page
shows what you have, what already has lyrics and notes, and adds the songs you pick. Karaoke song files travel both
ways (UltraStar in and out, and the common timed-lyrics formats in), and the TV gets out of the way of the song.
**Read "Redeploy from 0.2.0" below before you upgrade.**

### Your music library is the home page

* Opening the site lands on the **song library**: the songs in the game and the files in your music folders in one list,
  with search across both and filters (in the game / in your folders, has lyrics, has pitch). Every page of both lists is
  loaded, so a filter never misses a song.
* **Any number of music folders**, chosen by a host inside the one read-only folder mounted at `/music`
  (`MUSIC_HOST_ROOT`), are scanned into Postgres and rescanned on request.
* For each file the game records what it can already find: an UltraStar `.txt`, `.lrc`, `.ttml` or `.ass`/`.ssa` next to
  it, lyrics in its tags, then timed lyrics from LRCLIB (**Find lyrics online**, host only, in batches you can stop). A
  failed LRCLIB request leaves the file to try again; it is never remembered as "not found".
* Choose files and press **Add selected to the game**: each one is separated and its notes found, and a file that already
  has an UltraStar file or word-timed lyrics skips the steps it doesn't need. Upload and the API stay.

### Karaoke song formats

* **UltraStar import**: `POST /api/v1/songs/ultrastar` takes a song's `.txt` with its audio and cover, notes, pitch and timing included.
* **UltraStar export**: a host can download any song as an UltraStar zip (its `.txt`, audio and cover) from the lyrics page.
* **Timed lyrics**: one parser for LRC, enhanced (word-timed) LRC, TTML and ASS/SSA karaoke files.

### A guided first run

* A fresh install now opens on a **Get started** guide (`welcome.html`, pointed to from the library): create the first host,
  point the game at your music under `MUSIC_HOST_ROOT`, choose songs, test the microphone. What it shows comes from the
  server (`GET /api/v1/first-run`: three booleans), so an install that already has a host and folders never sees it.
* **No API key in the browser.** The add, library, music, notes and player pages no longer have a field for
  `KARAOKE_API_KEY`, keep it in the browser or send it: a signed-in host does every page action on their session, and a
  page that needs a host says "Sign in as a host to ..." with a link to the account page. The key stays a server setting
  for scripts and the API.
* The quick start now leads with `MUSIC_HOST_ROOT` and the host account. Uploading with `KARAOKE_API_KEY` stays, for scripts and the API.

* Signing up and signing in now say what went wrong (for example a password under 10 characters) instead of a bare
  status code, and the password rule is stated under the field.
* The music page and the library tell a visitor who is not signed in as a host that choosing folders needs a host, with
  a link to sign in, instead of showing an empty list.

### TV, remote and phones

* The TV shows **no QR code unless one is needed**: a small "connect a remote" code while no remote is connected, gone as
  soon as one connects. Mic codes appear only when someone presses **Add a mic** on the remote, and go once that phone joins.
* The remote and the phone (mic) page have a **Disconnect** button that leaves the TV room and returns the device to the
  app; the TV forgets it at once, and the remote code comes back when the last remote leaves.

### Security

* Logs carry no file paths, song details or full lookup URLs; separation errors log the error class, with the trace at DEBUG.
* The host audit log is pruned on a schedule.
* Uploads to the UltraStar route have their own size cap.
* The music-folder routes check that every path stays inside the music folder right where they use it, so GitHub's
  code scanning (CodeQL) reports nothing open in them.
* After signing in, the account page returns only to a page on this site: a crafted `?back=` link (such as `/\\host`)
  can no longer send you elsewhere.

### Redeploy from 0.2.0

* **Database:** two new migrations (music folders, and what each file has) run by themselves when the API starts.
  Back up first as before (`pg_dump`, see docs/storage.md).
* **Music:** set `MUSIC_HOST_ROOT` in `.env` to the folder that holds your music (a whole home or music folder is fine;
  it is mounted read-only). `MUSIC_DIR` still works. Then a host chooses folders inside it on the music page.
* **Redpanda:** see the next section; if your `.env` sets `SCHEMA_REGISTRY_URL`, make it `https://`.
* Then `docker compose --profile https up -d --build` (leave out `--profile https` if you don't use it).

### Redeploy: TLS on Redpanda's HTTP APIs

* The schema registry, HTTP proxy and admin API of Redpanda now speak HTTPS only, with the certificate you already have
  from `ops/redpanda-tls.sh` (nothing to regenerate). **If your `.env` sets `SCHEMA_REGISTRY_URL`, change it to
  `https://redpanda:8081`** (or delete the line: the default is right). `docker compose up -d` recreates the broker and the
  services; Redpanda's data is a tmpfs, so as on every recreation topics and anything queued are lost.
* Tools of yours on `localhost` ports 18081 (registry), 18082 (proxy) and 19644 (admin) now need `https://`,
  `--cacert ./data/redpanda-tls/ca.pem` and the login. The ports are unchanged and still `127.0.0.1` only.

## 0.2.0 (2026-12-05)

A karaoke night is now something you run from the TV, with phones as microphones, hosts who manage it and a scoreboard.
On the way to making the repository public, every route, container and connection went through a security sweep.
**Read "Redeploy from 0.1.0" below before you upgrade**: the stack won't start without a new `.env` value, and the
API key loses most of its powers.

### Hosts and accounts

* A **host role** on player accounts. A host is a player who signed in with an authenticator code or a passkey and was
  granted the role, from the command line or by another host. Each host action goes into an audit log
  (docs/security/hosts.md).
* The pages use the host's session instead of the API key. The queue has guest and host rules: a guest manages only
  their own turns.
* The API key opens only the scripts' routes (see the note below).
* A host can correct a song's lyric lines (words and start times) on a new lyrics page, linked from the notes page. The
  original lyrics are kept, so a correction can be reverted.
* Authenticator codes and passkey removal limit failed attempts.

### Phone rooms and the phone page

* One phone room per TV night. The TV releases the last singer's phone for the next singer.
* The phone and remote pages are one-handed and mobile first.
* A dropped phone rejoins its room by itself once the network is back.
* Room limits:
  * a quota per address, and a resume secret for taking a phone over
  * limits on frames and messages, and settings for each
  * when the server is full, the stalest room is evicted first, and connected rooms last
* The join QR code scales, keeps its size, and stays on the TV's screen.
* A host, or the API key, can list the open rooms (never their tokens).

### TV and player

* The TV:
  * night and song scoreboards
  * saves each turn's score under its singers, but only when a host has signed in on that TV
  * a layout you can read from the sofa
  * the remote code stays on screen during a song
* One design system:
  * shared tokens and components on every page
  * a home page and a shared header
  * links between a song's pages
  * a 404 page
* The player has a clearer visual hierarchy while you sing, and parallax scenes behind the notes.
* A **Low motion** setting, with lighter frames for remote desktops.
* A content security policy on every page, `style-src 'self'` included.
* Feedback, empty and error states:
  * an empty library says so
  * a failed song offers Try again, and Remove for hosts
  * the add page follows the whole job
* Accessibility work toward WCAG 2.2 AA.

### Video recordings and sharing

* A recordings page to list, play and delete your own takes.
* Share a recording by a private link, with a cap on views per address.
* A turn's video belongs to the singer's account, not the TV's.
* Deleting a recording revokes its share links, and deleting an account revokes all of the player's links.

### Separation options and the lab

* A song can carry several separation options. They run fastest first, so the song is playable at once and the better
  stems arrive when time allows.
* `IMPORT_SEPARATION_OPTIONS` chooses the options for imported songs.
* The listening lab compares them.

### Music folder import

* The "Find missing" lookups (LRCLIB, MusicBrainz and the Cover Art Archive) follow no redirects.
* The import passes the new upload caps and separation options through.

### MCP server

* A new MCP server for AI assistants:
  * read-only tools, and resources for the catalog, the queue, lyrics and notes
  * action tools behind scopes (`queue`, `admin`)
  * `list_phone_rooms`
* It runs as an optional compose service on HTTP (the `mcp` profile, behind Caddy), with a bearer token.
* mcp_service/README.md has the quick start.

### Security hardening

* **Redpanda:**
  * a SASL/SCRAM login, and TLS on the Kafka API from a private CA
  * logins on the schema registry, the HTTP proxy and the admin API
* **Containers:**
  * the images the project builds drop every capability and run with a read-only root
  * MinIO, Caddy and the backup run as an unprivileged user (`DATA_UID:DATA_GID`)
  * third-party images are pinned by digest
* **Network:**
  * the broker, console, MinIO and health ports listen on `127.0.0.1` only
  * the compose network has a fixed subnet, and `X-Forwarded-For` is trusted only from it
* **Uploads:** caps you can set in `.env`, and the cover counts towards the body cap.
* **Errors and logs:**
  * error bodies use fixed messages
  * logs leave out tokens, paths and dumps
  * `/health` reports less
* **Supply chain:**
  * dependency and image audits
  * static and secret scans in CI
  * Node on the LTS image
  * filelock 4.3.3, for the moderate advisory where ReadWriteLock could remove unrelated empty folders
* **Removed code:** dead code that vulture and knip found.
* **New docs:** SECURITY.md, a quick start and third-party notices.

### Fresh installs

* A fresh clone starts with `docker compose up -d --build` and nothing by hand. A one-shot `init` service hands empty
  data folders to the unprivileged user, and makes the broker's certificate when there is none.

### Tests and e2e

* A Playwright Test harness that drives several browsers in one test. End-to-end specs cover:
  * adding a song on the real pipeline
  * solo singing, in tune and off key
  * a whole night with a TV, a remote and three phones
  * phone edge cases
  * your music
  * checking the notes
  * the listening lab
  * passkeys under the CSP
  * the old `night.mjs`, ported and retired
  * a sweep of every page
* The old smoke and night scripts are retired: the Playwright suite is the end-to-end check.
* `scripts/test-changed.sh`:
  * records a tree that passed and skips running it again
  * takes the full-check lock only around its server sections
  * runs the e2e in everything mode
* Test servers:
  * take ports below the ephemeral range
  * leave no containers, volumes or npm homes behind
  * give each test its own topic
  * cap the test Redpanda's memory
* Host route tests use deterministic authenticator codes.
* A pinned duplication scan, and a report of complexity hot spots.
* CI's full job prints each browser test as it runs, fails fast with the stack's logs if one hangs, and uploads the
  Playwright traces. The leftover wasm-pitch prototype workflow is gone.

### Redeploy from 0.1.0

Do these in order. The commands assume the `https` profile; leave `--profile https` out if you don't use it.

1. **Let the queue drain, then back up.** Redpanda is recreated, and its data is a tmpfs, so a separation still queued
   is lost. With the 0.1.0 stack still running:

   ```bash
   docker compose exec -T postgres pg_dump -U karaoke --format=custom karaoke > catalog-before-0.2.0.dump
   docker compose --profile https down
   sudo cp -a "${MINIO_DATA_DIR:-./data/minio}" minio-before-0.2.0
   ```

   Use your own `POSTGRES_USER` and `POSTGRES_DB` if you changed them. docs/storage.md says how to restore a dump.
   Keep both copies somewhere other than this disk.
2. **Update the code** to 0.2.0 (`git pull` on `main`, or check out the release).
3. **Add the new values to `.env`.** Copy each one from `.env.example`.

   | Value | When | Default | Notes |
   |---|---|---|---|
   | `REDPANDA_SASL_USER` | **required** | none | For example `karaoke`. Compose refuses to start without it. |
   | `REDPANDA_SASL_PASSWORD` | **required** | none | `openssl rand -hex 24`. Use hex, with no `:`. |
   | `KARAOKE_MCP_TOKEN` | required with the `mcp` profile | none | `openssl rand -hex 24`. Without it the MCP server doesn't start. |
   | `KARAOKE_MCP_SCOPES` | optional | blank: read-only | `queue`, `admin` or `queue,admin` add the action tools. |
   | `REDPANDA_TLS_DIR` | optional | `$KARAOKE_DATA_DIR/redpanda-tls` | The broker's certificate folder. See below. |
   | `DATA_UID`, `DATA_GID` | optional | `10001`, `10001` | The user MinIO, Caddy and the backup run as. |
   | `IMPORT_SEPARATION_OPTIONS` | optional | `fast,melband,high,bsr368` | The separation options an import runs, fastest first. |
   | `MAX_UPLOAD_MB` and the other `MAX_*` caps | optional | 100 MB, 64 KiB manifest, 1 MiB lyrics and sidecar, 10 MiB cover, 1800 s audio | Raise Caddy's `max_size` in ops/Caddyfile if you raise the upload or cover cap. |
   | `TRUSTED_PROXIES` | optional | the compose subnet | Who `X-Forwarded-For` is believed from. Never `*`. |
   | `COMPOSE_SUBNET` | optional | `10.201.164.0/24` | Change it only if it clashes with a network you use. |

   - **The Redpanda TLS certificate** (`REDPANDA_TLS_DIR`) needs no step of yours: the `init` service runs
     `ops/redpanda-tls.sh` when `ca.pem` is missing. To keep it somewhere else, set `REDPANDA_TLS_DIR` and run
     `ops/redpanda-tls.sh` yourself first. `ops/redpanda-tls.sh --force` rotates it; restart the stack after.
   - The phone-room limits (`PHONE_*`) and share-link view limit keep their built-in defaults. docs/security/phone-rooms.md
     lists them.
4. **Hand the data folders to the unprivileged user, once.** In 0.1.0 MinIO, Caddy and the backup ran as root, so their
   folders belong to root. `init` only hands over *empty* folders, so an existing install does this by hand, as root,
   with the stack stopped (it was stopped in step 1), **before the first start of the new images**. If you skip it,
   MinIO, Caddy and the backup job, which now run as `DATA_UID`, can't write their folders:

   ```bash
   sudo ops/migrate-data-ownership.sh --dry-run   # what it would change
   sudo ops/migrate-data-ownership.sh
   ```

   It runs `chown -R` with `DATA_UID:DATA_GID` on `MINIO_DATA_DIR`, `CADDY_DATA_DIR` and `BACKUP_DATA_DIR`. It reads
   those settings from `.env`, so set `DATA_UID` and `DATA_GID` first if you change them. It leaves Postgres and the music
   folder alone. Afterwards your own login needs `sudo` to read those folders.
5. **Rebuild and start:**

   ```bash
   docker compose --profile https up -d --build
   ```

   Add `--profile mcp` for the MCP server. It needs the `https` profile, because Caddy serves it at
   `https://<host>:HTTPS_PORT/mcp`.
   - **Database migrations 0007 to 0010** (hosts, host actions, turn players, queue owners) run by themselves when
     `karaoke-app` starts (Alembic upgrades to head). There's no separate command. They only add tables and columns, and
     existing rows are kept, so a 0.1.0 database needs no data step.
   - Queue entries from before the upgrade have no owner or player. That's expected, and they still play.
   - The separator's models download again into the new `separation-tmp` volume.
   - Lyric corrections are stored beside each song's own lyrics in the MinIO lyrics bucket (`<song id>.edited.json`), so
     they need no migration either.
6. **Check the stack:**

   ```bash
   docker compose ps -a init                  # Exited (0); its log says what it left alone
   docker compose --profile https ps          # every service up, and healthy where it has a check
   curl http://localhost:8000/health          # {"status":"ok","service":"karaoke-app"}
   ```

   With the `mcp` profile, `mcp-service` should show `healthy`.
7. **Make the first host, now that the new app is up.** After the upgrade no account is a host, and the API key no longer
   opens the managing routes (see the note below). Until there's a host, nobody can delete songs, correct notes or
   lyrics, or grant hosts. Making a host needs the new app running, so it comes after the start, not before:
   1. sign in once on the site with the player you want (or sign up)
   2. turn on an authenticator app or a passkey on the Account page
   3. run:

   ```bash
   docker compose exec karaoke-app /app/.venv/bin/python -m host_cli grant <name>
   ```

8. **Your own tools:**
   - anything that talks to the broker on `localhost:19092` now needs the login and TLS (`REDPANDA_SASL_USER`,
     `REDPANDA_SASL_PASSWORD`, `REDPANDA_TLS_CA=./data/redpanda-tls/ca.pem`)
   - the broker, console and MinIO ports now listen on `127.0.0.1` only, so reach them over an SSH tunnel from another
     machine

   docs/security/containers-and-network.md has the details.

### Redeploy notes: the API key now opens only the scripts' routes

Bead `karaoke-security-api-key-scope`. `KARAOKE_API_KEY` used to open every managing route. It now opens only the routes
the scripts call:

* `POST /api/v1/songs` (ingest, the batch runner, curl)
* `POST /api/v1/songs/{id}/reprocess` and `POST /api/v1/reprocess`
* `PUT /api/v1/songs/{id}/stems/active` (the batch runner)
* `POST /api/v1/music/import` (the MCP server)

A signed-in host ([docs/security/hosts.md](docs/security/hosts.md)) still opens those, and is now the only way into
the rest: deleting a song, note and lyric corrections, word timing, the lyrics and cover backfills, the debug pitch
traces, and granting or revoking hosts. A request with only the key gets `401` there.

Before you redeploy:

* **Make a host first** if you have none: sign up, turn on an authenticator app or a passkey, then run
  `docker compose exec karaoke-app /app/.venv/bin/python -m host_cli grant <name>`. `POST /api/v1/hosts` with the key
  no longer works. "First" means as soon as the new app is up, not before: coming from 0.1.0, the host role and
  `host_cli` arrive with this release (step 7 above).
* **Scripts of your own** that send the key to any other route stop working; do that from a host's browser instead.
  The batch runner and the MCP server need no change.
* **The pages** already use a host's session instead of the key. Someone who is not a host can still paste the key to
  upload, but no longer to correct notes or get word timing.

## 0.1.0

First public version.

* Ingest API for song packages (`POST /api/v1/songs`) with API-key authentication; UUID song ids.
* Separation with audio-separator (`high` and `fast` presets) and notes with SwiftF0; only the separator uses the GPU.
* Player with piano roll, timed lyrics, microphone input, live scoring, latency calibration and a results screen.
* Song entry page with upload progress and per-stage status.
* Synthesised test audio; end-to-end tests through the services and through the API.
