# One app: design note (2026-12-10)

The user's direction: one app, everything unified; usable for a karaoke night by the weekend. Bugs first, then
unification, then end-user experience. This note fixes who owns what so five workers can build in parallel. Commit it
to the repo as `docs/design/one-app.md` in library-sing's first PR (docs commit); the others read it from here until then.

## The app has two halves and one phone app

1. **Find and queue** (library-sing): `index.html` becomes the one screen to find, manage and queue songs.
   - Tabs: Ready to sing / Your music (not processed) / Processing queue (as the library has now).
   - Each ready song: **Sing now** (opens the playing page in solo mode with that song) and **Add to queue**
     (adds to the night's queue, the signed-in player as singer).
   - The night's queue sits beside the list (collapsible on a phone-sized screen); hosts can reorder and remove.
   - Host management stays in reach on the same screen: folders, Find names, Find what's missing, processing.
   - `player.html` song picking and the old "Sing" list redirect here.
2. **Play** (player-tv): one playing page, `play.html` (or `player.html` kept as the file), two modes:
   - **solo**: one person, this device's mic, practice tools (5 s jumps, guide vocals, check the notes), scoring.
   - **party** (TV): full screen, plays the night's queue, phones are remote and mics, singer videos at the top
     edge of the roll, QR codes only on request (as today's tv.html).
   - Same rendering, audio, scoring and controls code for both; the mode only changes layout and inputs.
   - `tv.html` and `player.html?tv=1` keep working (redirect or alias to party mode).
3. **Phone** (phone-app): one phone page (`phone.html`; `remote.html` redirects) that is remote + mic + video.
   - Connect → sign in (or create an account) → remote. Toggles: Mic on/off, Video on/off, mic picker.
   - Remote controls mirror the playing page's control set (see "Controls" below), filtered by role.
   - Queueing from a phone makes that phone's player the singer. When a song starts, other phones see
     **Join as duet** / **Take over** for a short window (named constant); the owner is told; take-over
     re-allocates the queue entry to the new singer.

## Shared interfaces (agree, then build against them)

- **Controls**: one list of control ids and their messages, in a new shared module
  `frontend/js/controls.ts` (owner: player-tv; others import, never redefine). Each control:
  `{ id, label, role: "anyone"|"singer"|"host", kind: "button"|"toggle"|"level"|"choice" }`. Examples: play, pause,
  back5, forward5, vocals (toggle + level), voiceLevel, backingLevel, scene, next, skip.
- **Room protocol**: messages between TV and phones stay on the room WebSocket; new message types are added by
  phone-app in `karaoke_app` room code and documented in `docs/api.md`. player-tv consumes them through a
  small adapter, `frontend/js/room-client.ts` (owner: phone-app).
- **Queue API**: existing queue routes; any change (singer ownership, duet, take-over) is phone-app's, with tests.
  library-sing reads the queue through those routes only.
- **Navigation**: one shared header (`site-header.ts`, owner: library-sing) with: Library (find and queue), Play,
  Account, Admin (admins).

## Ownership (no one edits another's files; ask the coordinator)

| Worker | Owns |
|---|---|
| player-tv | `app.ts`, `player.html`, `tv.html`, `tv-page.ts`, `tv.ts`, roll, scoring, `backdrop.ts`, new `controls.ts` |
| library-sing | `index.html`, `home-*.ts`, `music.html`, `music-page.ts`, recordings and melody pages, `site-header.ts` |
| phone-app | `phone.html`, `remote.html`, `phone*.ts`, `remote*.ts`, new `room-client.ts`, room/queue server code |
| misc-ux | Admin pages and settings, account page, lyric alignment |
| tests-parallel | `scripts/test-changed*.sh`, `shared/testing/`, compose test overrides |
| find-missing | enrich/lookup modules, the Find what's missing control |

Slices: each worker ships small, usable PRs into dev in this order: (1) its bugs, (2) the skeleton of its half
using the shared interfaces, (3) the rest. Keep old URLs working throughout.
