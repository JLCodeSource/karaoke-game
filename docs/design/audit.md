# Design audit of the player pages

This is a heuristic review of every page at the size it is used at. It is the first step of the front-end design work
(`karaoke-frontend.10`). Each finding names a page, the problem, a severity, the heuristic it breaks and a suggested
fix. It also names the bead that will carry the fix.

## How it was done

- **Pages:** `index`, `account`, `player`, `tv`, `remote`, `phone`, `music`, `melody` and `lab`, served as the browser
  tests serve them. The policy from `frontend/e2e/static.mjs` applies, and a small fake of the game server answers the
  API, in the manner of `frontend/e2e/smoke.mjs`. The songs, names and lyrics are invented.
- **Sizes:** each page at three sizes:
  - desktop, 1440x900
  - TV, 1920x1080
  - phone, 390x844 with touch
- **States:**
  - a library with songs, and an empty one
  - a queue with turns, and an empty one
  - signed in, and a guest
  - a music folder, and none
  - the TV before and after its start press
  - the player while a song plays
  - a song being processed after an upload
- **Measurements:** sideways scroll, tap targets under 44 px, the smallest text on the page, and an axe-core scan
  (desktop and phone).
- **Script:** the capture script was a throwaway and is not kept. Its job belongs to the screenshot and accessibility
  checks of `karaoke-frontend.12`.
- **Heuristics:**
  - Nielsen's ten usability heuristics (H1 to H10, named below)
  - 10-foot UI rules for the TV: readable from about 3 m, no pointer controls, overscan-safe edges
  - one-handed phone use: thumb reach, targets of at least 44 px, the main action first
  - WCAG 2.2 AA where a finding is about accessibility
- **Severity:**
  - **High:** stops or misleads a first-time user, or makes a page unusable at its size.
  - **Medium:** slows people down or confuses them, though there is a way round it.
  - **Low:** polish.

### Heuristics referred to

| | |
|---|---|
| H1 | Visibility of system status |
| H2 | Match between the system and the real world |
| H3 | User control and freedom |
| H4 | Consistency and standards |
| H5 | Error prevention |
| H6 | Recognition rather than recall |
| H7 | Flexibility and efficiency of use |
| H8 | Aesthetic and minimalist design |
| H9 | Help users recognise, diagnose and recover from errors |
| H10 | Help and documentation |

## What works

These are worth keeping as the pages change.

- **Measurements:** no page scrolls sideways at any of the three sizes. No page logged an error of its own, beyond the
  fake server's missing routes.
- **Remote (`remote.html`):** already mobile first.
  - The current turn and its big skip button come first.
  - Then the waiting turns, with arrow and remove buttons of 44 px or more.
  - Then the song search.
  - Songs that can't be sung yet are greyed, with a reason tag.
- **TV start screen:** one huge "Start the night" button, a large QR code and the address in large text. The HTTPS note
  is in plain words.
- **Error and warning copy:** mostly in plain language. Examples:
  - "This song has no separate vocal track, so there is nothing to check the notes against."
  - The account deletion warning, which spells out what goes.

## Across the app

**X1. There is no home page or shared navigation.** High. H4, H6, H3.
- The player page acts as the home, with tonight's queue and the song list. That is only clear once you have found it.
- Each other page has one "Back to the player" link inside its intro text, worded differently from page to page ("Back
  to the player" and "To the player").
- The TV, remote and phone pages have no way back.
- Nothing links a song's player, notes and lab pages to each other. The lab is reachable only from the music page.
- **Fix:** a shared header on the desktop pages with Sing, Tonight, Add songs, Your music and Account. The signed-in
  name and host role go on the right. Each song row gets "Sing", "Check the notes" and "Compare separations".
- Bead: `karaoke-frontend.13` (navigation).

**X2. Admin actions ask the user to paste the server's API key into the page.** High. H2, H5, security.
- Pages and fields:
  - Add a song: "API key (the server's KARAOKE_API_KEY)"
  - player: "Get word timing" with an API key box
  - Your music: import
  - Check the notes: "API key (to save)"
- A guest is asked for a deployment secret by its environment variable name. Whoever types it can do anything the key
  allows.
- **Fix:** a signed-in host does these actions with their session. The key fields go, and anyone else sees "Sign in as
  a host to do this".
- Bead: `karaoke-players-host-role`, noted there.

**X3. Every page draws its own controls.** Medium. H4, H8.
- On the desktop pages, buttons, inputs, headings and spacing differ from page to page, and the small grey buttons all
  carry the same weight.
- The TV and remote use a different, newer style: dark cards, letter-spaced headings and a pink accent.
- No page has a primary-button style: Upload, Sign in, Play and Save corrections look like Restart or Undo.
- **Fix:** take the TV and remote style as the starting point for the shared tokens and components, with one primary
  button per screen.
- Bead: `karaoke-frontend.11` (design system).

**X4. Contrast and structure faults found by axe.** Medium. WCAG 2.2 AA (1.4.3, 1.3.1, 2.5.8).
- **Contrast:**
  - The player's lyric lines not yet sung fail contrast: 12 to 19 nodes on every player view (grey text on the slate
    lyric panel).
  - The phone page's "Start microphone" button fails contrast (white on the light indigo button).
- **Structure:**
  - The phone and TV pages have no `main` landmark, and their content sits outside any landmark.
  - The music table has two empty column headers (the cover and the action columns).
- **Target size:** several controls are below WCAG 2.2's 24 px minimum target size:
  - the music page's checkboxes, at 20x13 px
  - the player's "Fair rotation" checkbox, at 13x13 px
  - the queue's arrow and remove buttons on the player page, at about 32x22 px
- **Fix:** raise the lyric grey and the button colour to 4.5:1. Wrap each page in `main`. Label the empty headers
  ("Cover", "Actions"). Grow the checkboxes and small buttons through their label or padding.
- Bead: `karaoke-frontend.18` (accessibility), noted there.

## Add a song (`index.html`)

![Add a song, desktop](audit/index-desktop.png)

**I1. The form starts with a server secret, and shows a developer's file format.** High. H2, H10.
- The first field is the API key (X2).
- The lyrics field explains itself as `lyrics.json, a list of {"text", "start", "duration"}`.
- A first-time user can't fill this in.
- **Fix:**
  - The API key goes with X2.
  - Accept plain-text or LRC lyrics, or just say "Lyrics file (optional)" with a link to the format.
  - Better still, point first to "Your music", which finds lyrics itself.
- Bead: `karaoke-frontend.19` (first run), noted there.

![Add a song while it is processed, desktop](audit/index-processing-desktop.png)

**I2. The progress bar reads as finished while the song is still processing.** Medium. H1.
- After upload the bar is full: it measures the upload.
- Below it, "Separating vocals: working" can take minutes, with no estimate and nothing moving.
- When processing ends the page says "Done." with no link to sing the song.
- **Fix:** one progress display for the whole job: upload, then a step per stage with a spinner, an elapsed time and a
  typical duration. At the end, "Sing it now" and "Add another".
- Bead: `karaoke-frontend.17` (feedback states), noted there.

## Player (`player.html`)

![The player as the home page, desktop](audit/player-home-desktop.png)

**P1. Developer controls sit in the main toolbar.** Medium. H8, H2.
- The first row of the player is a "Song id" box with Load, and a "Try mock data" link.
- With a song loaded, "Get word timing" and its API key box sit under the lyrics.
- These are for debugging or for the host, not for singers.
- **Fix:** move them behind `?debug=1` (or into the host tools once the host role exists), and pick songs from the
  list.
- Bead: `karaoke-frontend-player-dev-controls` (new).

**P2. A failed or unfinished song is a dead end.** Medium. H9.
- "Glass Garden" shows a "failed" tag, and "Slow Train Home" shows "being prepared".
- Neither says why, how long, or what to do next (retry, delete, check the notes).
- **Fix:** each tag opens the song's status, with the failing stage in plain words and a retry or remove action.
- Bead: `karaoke-frontend.17`, noted there.

![The player with a song loaded, desktop](audit/player-controls-desktop.png)

**P3. Too many controls of equal weight under the song.** Medium. H8.
- About twenty controls share two rows with the same style: Play, Restart, Enable microphone, Use phone, Calibrate,
  the Lyrics and Audio delay nudges, Music, Key, Suggest, Find my range, Speed, Effects, Effect sounds and the loop
  hint.
- Play is no easier to find than Calibrate.
- **Fix:** a big Play and a Microphone button. Key, Speed and Music in one row. Lyrics offset, Audio delay and
  Calibrate in a "Timing" drawer. Effects in settings.
- Bead: `karaoke-frontend.16` (player hierarchy), noted there.

![The player on a phone](audit/player-phone.png)

**P4. On a phone, Play is below the fold.** Medium. One-handed use.
- At 390x844, the first screen holds the title, the song-id row, the note roll, the lyrics and the word-timing box.
- Play is at about 770 px, and the rest of the controls run to 1,200 px.
- **Fix:** put the Play and Microphone controls in a sticky bottom bar within thumb reach, and drop the song-id row on
  small screens (P1).
- Bead: `karaoke-frontend.15` (phone layout), noted there.

## TV (`tv.html`)

![The TV during a song, 1920x1080](audit/tv-singing-tv.png)

**T1. The phone-microphone hint on the TV is 13 px.** High. 10-foot UI.
- Under the lyrics, "Scan with your phone's camera, then tap Start microphone." and its address are about 13 px on a
  1080p screen. That is unreadable from a sofa.
- The player page draws it inside the TV's frame, at desktop size.
- **Fix:** the TV mode of the player scales its own text and the phone box, at 28 px or more for body text. Or the TV
  draws the phone QR in its side column, like the remote one.
- Bead: `karaoke-frontend.14` (TV layout), noted there.

**T2. The side column runs off the bottom of the screen.** Medium. 10-foot UI (overscan-safe area).
- While a song plays, "Up next", "Singer's video" and "Scan to add songs" stack to more than 1080 px.
- The remote's address and the HTTPS note are cut off. On a TV with overscan, the QR code's edge is at risk too.
- **Fix:**
  - Keep the column within a 5% safe margin.
  - Shrink the QR panel to the code and a short address.
  - Or show it only between songs.
- Bead: `karaoke-frontend.14`, noted there.

**T3. A dropdown on the TV screen ("Singer's video").** Medium. 10-foot UI, H7.
- The video layout is chosen with a select box on the TV, which needs a mouse or keyboard at the screen.
- **Fix:** choose it on the remote (or the singer's phone). The TV only shows the current choice.
- Bead: `karaoke-frontend.14`, noted there.

![The TV with nobody singing, 1920x1080](audit/tv-idle-tv.png)

**T4. The idle TV leaves its labels and panels empty.** Low. H1, H8.
- With nobody singing, "Now singing" stays as a heading over nothing, and "Up next" is an empty card.
- The remote's empty state says "Nobody is waiting. Add a song below." The TV says nothing there.
- The centre message doesn't point at the QR code it depends on.
- **Fix:** hide the empty headings, or fill them ("Nobody waiting yet"). Say "Scan the code on the right to pick a song"
  in the centre. An attract loop (recent scores, a song suggestion) can follow.
- Bead: `karaoke-frontend.14`, noted there.

## Remote (`remote.html`)

![The remote on a phone](audit/remote-phone.png) ![The remote with an empty library](audit/remote-empty-phone.png)

**R1. With no songs at all, the remote says "No songs match."** Medium. H1, H9.
- In an empty library, nothing has been searched for, so "No songs match." reads as a failed search.
- The disabled "Nobody is waiting" button looks like a button.
- **Fix:**
  - Say "No songs yet. Add songs on the computer at /index.html or Your music."
  - Show the empty turn card as text, not a dead button.
- Bead: `karaoke-frontend.17`, noted there.

**R2. "Fair rotation" is a 24 px checkbox with no explanation.** Low. H10, one-handed use.
- It is the remote's only small target, and nothing says what fair rotation does.
- **Fix:** a full-width switch row with a one-line hint ("Singers take turns instead of first come, first served").
- Bead: `karaoke-frontend.15`, noted there.

## Phone microphone (`phone.html`)

![The phone microphone page](audit/phone-mic-phone.png)

**F1. The page says how to open it, after it has been opened.** Low. H8.
- "Open this page from the QR code on the player." is shown to someone who just did so.
- The privacy note mentions recording "below", where nothing appears until the microphone starts.
- **Fix:** drop the instruction once the page has a room in its address. Say what happens next: "Your phone will be
  the microphone for the song on the TV."
- Bead: `karaoke-frontend.15`, noted there. The button contrast is in X4.

## Account (`account.html`)

![The account page, signed in, desktop](audit/account-signed-in-desktop.png)

**C1. The signed-in page is titled "Sign in".** Low. H4, H1.
- The heading and the page title stay "Sign in" after signing in.
- The guest view has a large unexplained gap between the password hint and the buttons.
- **Fix:** "Your account" when signed in, and no empty space where the authenticator-code field is hidden.
- Bead: `karaoke-frontend.13`, noted there.

## Your music (`music.html`)

![Your music, desktop](audit/music-desktop.png)

**M1. A cover that fails to load shows the browser's broken-image icon.** Low. H8.
- The cover `img` in `frontend/js/music-page.ts` has no error fallback.
- When the art can't be read (a moved file, a damaged tag), the row shows a broken image with an empty box.
- **Fix:** on `error`, swap to the same placeholder the rows without art use.
- Bead: `karaoke-frontend-music-cover-fallback` (new).

![Your music with no folder set, desktop](audit/music-no-folder-desktop.png)

**M2. With no music folder, the page still shows controls that do nothing.** Medium. H5, H8.
- The search box, the API key box and "Import selected" stay on screen under "No music folder is set".
- **Fix:** show only the set-up message, with the step and a link to the fresh-install docs. Hide the rest until a
  folder is set.
- Bead: `karaoke-frontend.19` (first run), noted there.

## Check the notes (`melody.html`)

![Check the notes, desktop](audit/melody-desktop.png)

**N1. The position label can run past the end of the song.** Low. H1.
- For a short song the label reads "0.0-12.0 s of 8 s": the 12-second view isn't clamped to the song's length
  (`frontend/js/melody-page.ts`).
- **Fix:** clamp the end of the range to the song length.
- Bead: `karaoke-frontend-melody-range-label` (new).

**N2. The legend is colour only.** Low. WCAG 1.4.1.
- note, suspect, selected and vocal are told apart only by small colour squares, and "suspect" and "selected" are close
  in hue.
- **Fix:** add a pattern or outline difference: suspects outlined (as the intro already says), the selection with
  handles.
- Bead: `karaoke-frontend.18`, noted there.

## Listening lab (`lab.html`)

![The listening lab, desktop](audit/lab-desktop.png)

**L1. Choosing a song can end at "needs at least two options", with no way on.** Medium. H9, H5.
- Every song is offered. Most have only one separation, and the lab then says "This song needs at least two options
  to compare." It doesn't say how to get a second one.
- **Fix:** list only the songs with two or more options, or offer "Separate it another way" on the spot.
- Bead: `karaoke-frontend.17`, noted there.

## Outcome

| Finding | Severity | Bead |
|---|---|---|
| X1 no home or shared navigation | High | karaoke-frontend.13 |
| X2 API key typed into pages | High | karaoke-players-host-role |
| X3 per-page styles, no primary button | Medium | karaoke-frontend.11 |
| X4 contrast, landmarks, target size | Medium | karaoke-frontend.18 |
| I1 secret and file format in the add form | High | karaoke-frontend.19 |
| I2 progress reads as finished | Medium | karaoke-frontend.17 |
| P1 developer controls in the toolbar | Medium | karaoke-frontend-player-dev-controls (new) |
| P2 failed songs are dead ends | Medium | karaoke-frontend.17 |
| P3 controls of equal weight | Medium | karaoke-frontend.16 |
| P4 Play below the fold on phones | Medium | karaoke-frontend.15 |
| T1 13 px hint on the TV | High | karaoke-frontend.14 |
| T2 side column off screen | Medium | karaoke-frontend.14 |
| T3 dropdown on the TV | Medium | karaoke-frontend.14 |
| T4 empty idle panels | Low | karaoke-frontend.14 |
| R1 "No songs match" in an empty library | Medium | karaoke-frontend.17 |
| R2 unexplained small checkbox | Low | karaoke-frontend.15 |
| F1 stale instruction on the phone page | Low | karaoke-frontend.15 |
| C1 "Sign in" heading when signed in | Low | karaoke-frontend.13 |
| M1 broken cover icon | Low | karaoke-frontend-music-cover-fallback (new) |
| M2 controls with no music folder | Medium | karaoke-frontend.19 |
| N1 range label past the end | Low | karaoke-frontend-melody-range-label (new) |
| N2 colour-only legend | Low | karaoke-frontend.18 |
| L1 lab dead end | Medium | karaoke-frontend.17 |

None was rejected.
