# Complexity hot spots

Functions and files ranked by complexity and size, measured on 2026-12-04 against `dev` at `3086a69`
(bead `karaoke-quality-complexity-hotspots`). Tests, migrations and vendored code are left out.

## How to measure it again

```bash
# Python: McCabe complexity (ruff C901; ruff.toml does not enable it, so --isolated)
uvx ruff@0.12.9 check --isolated --select C901 --config 'lint.mccabe.max-complexity=7' \
  --exclude '**/tests/**,**/migrations/**,frontend' .
# Python: radon's cyclomatic complexity (it also counts and/or and conditional expressions) and maintainability index
uvx radon@6.0.1 cc -s -n C --exclude '*/tests/*,*/migrations/*,*/.venv/*' karaoke_app notes_service \
  separation_service mcp_service shared utils scripts prototypes
uvx radon@6.0.1 mi -s -n B --exclude '*/tests/*,*/migrations/*,*/.venv/*' karaoke_app notes_service \
  separation_service mcp_service shared utils scripts prototypes
# Files over 500 lines
git ls-files '*.py' '*.ts' | grep -vE '(^|/)tests?/|test_|\.test\.ts|migrations/|vendor/|\.d\.ts|e2e/' \
  | xargs wc -l | sort -rn | awk '$1>500'
```

- **TypeScript:** ESLint 9.39.1's `complexity` rule (over 10) and `max-lines-per-function` (over 80, blank lines and
  comments not counted), with the `typescript-eslint` 8.46.2 parser, over `frontend/js` and `frontend/services`. The
  player has no ESLint setup, so this ran from a throwaway config outside the repo.
- lizard was tried for TypeScript and dropped: its parser runs neighbouring functions together (it gave the
  four-line `rms()` in `pitch.ts` 25 lines).

## Files over 500 lines

| File | Lines | Notes |
| --- | --- | --- |
| `frontend/js/app.ts` | 942 | `setup()` alone is 545 lines (99 to 644). **Worst in the repo.** |
| `karaoke_app/api.py` | 866 | 79 top-level definitions; the song, ingest, lyrics and reprocess routes. The other route groups already have their own `*_routes.py`. Lowest maintainability index in the services (radon B, 17.3). |
| `shared/utils/redpanda.py` | 646 | Most of it is one class, `RedpandaClient` (lines 206 to 643). Every method is short (none scores above 7 on C901). Big but even; leave it. |
| `scripts/batch_runner.py` | 569 | A host script (radon MI B, 13.6); `process()` is C901 9. |
| `prototypes/pitch/compare.py` | 558 | A prototype; `cmd_report()` is radon F (41) and 120 lines. Not worth splitting. |

## Python functions

ruff's McCabe count tops out at 10, so no Python function is far gone. radon scores higher where a function is a long
run of `and`/`or` and conditional expressions.

| Function (file:line) | ruff C901 | radon | Lines | Verdict |
| --- | --- | --- | --- | --- |
| `get_song`, `karaoke_app/api.py:469` | 7 or less | **D (21)** | 40 | Builds the player's song payload with a dozen inline conditionals. Worth a helper for the lyrics part (timed, plain, lookup status). Part of `karaoke-split-api-routes`. |
| `find_lyrics`, `karaoke_app/lookups.py:275` | 10 | C (20) | 49 | The "prefer a word-synced record among the best fits" loop is its own step. **Bead** `karaoke-simplify-lyrics-pick`. |
| `_read_tags`, `karaoke_app/music_scan.py:94` | 10 | C (18) | 40 | One branch per tag format (ID3, MP4, Vorbis, pictures). Branching on format is what it does; leave it. |
| `find_cover`, `karaoke_app/lookups.py:347` | 10 | C (17) | 45 | MusicBrainz then Cover Art Archive with fallbacks. Same bead as `find_lyrics`. |
| `rate`, `karaoke_app/difficulty.py:58` | 7 or less | C (16) | | A scoring formula; radon counts its guards. Leave it. |
| `parse_lyricsfile`, `karaoke_app/lookups.py:219` | 7 or less | C (16) | | A parser. Leave it. |
| `compute_status`, `karaoke_app/status.py:22` | 7 or less | C (15) | | Leave it. |
| `segment_notes`, `notes_service/note_segmenter.py:104` | 10 | C (15) | 60 | A segmentation loop; tested. Leave it. |
| `reprocess`, `karaoke_app/processing.py:75`; `SingingQueue.add`, `karaoke_app/singing_queue.py:116`; `align_lines`, `shared/utils/lyric_align.py:111` | 7 or less | C (14) | | Leave them. |
| `room_socket` and `_relay`, `karaoke_app/phone_routes.py:325`/`:276` | 9, 10 | C (13), C (12) | | WebSocket relay loops. Leave them. |
| `extract_melody`, `notes_service/melody_extractor.py:38` | 7 or less | | **93** | The longest service function. Long rather than branchy. Leave it for now. |
| `_process_command`, `notes_service/notes_command_handler.py:201`; `handle_split`, `separation_service/separation_command_handler.py:233` | | | 78, 76 | Long because every status event is spelled out by hand; `karaoke-dedup-handler-events` (from the duplication scan) shortens both. |
| `ingest_package`, `karaoke_app/api.py:337` | 9 | C (12) | 62 | Moves with `karaoke-split-api-routes`. |

Everything else is radon B or better.

## TypeScript functions

| Function (file:line) | Complexity | Lines | Verdict |
| --- | --- | --- | --- |
| `setup`, `frontend/js/app.ts:99` | 17 | **545** | One closure holding the whole song page: key change, stem mixer, render loop (the arrow at `:306`, complexity 18), mic and phone input (`:361`, 14), results and leaderboard (`:523`, 11), practice loops and offsets. **Bead** `karaoke-split-app-setup`. |
| `detectMpm`, `frontend/services/pitch-worklet.ts:139` | **33** | | The highest in the repo. The McLeod pitch method in one function: gate, NSDF, key maxima, pick, interpolate. **Bead** `karaoke-simplify-pitch-detectors`. |
| `detectPitch`, `frontend/js/pitch.ts:51` | 21 | | YIN in one function; same bead. |
| `normalizeSong`, `frontend/js/api.ts:26` | 21 | | Field-by-field checks of the song JSON. Long but flat; leave it. |
| `TrailBuffer.add` and `runs`, `frontend/js/trail.ts:98`/`:133` | 21, 13 | | Leave them for now; tested drawing state. |
| `loadLevels`, `frontend/js/mix.ts:66`; `drawRoll`, `frontend/js/roll.ts:138` | 17, 17 | | `loadLevels` validates stored JSON; `drawRoll` takes 12 parameters. Leave them for now. |
| `joinAsPhone`, `frontend/js/phone.ts:262` | under 10 | 107 | Long; next after `setup` if the phone page grows. |
| `createScorer`, `frontend/js/score.ts:114`; `createStemRig`, `frontend/js/stem-rig.ts:45` | under 10 | 95, 84 | Factories returning closures; just over 80 lines. Leave them. |
| 15 more between 11 and 13 | 11 to 13 | | `account.ts` `call`, `countdown.ts` `cueAt`, `word-timing.ts` `fetchWordTiming`, `calibration.ts`, `ingest.ts` `pollStatus`, `music-page.ts` `lookUp`, `sync.ts` `groupWordsIntoLines`, `ghost.ts` `saveIfBest`, `melody-page.ts:251`, `phone.ts` `delayFromStats`, `stem-rig.ts:60`, `tv-bridge.ts` `parseReport`, `voice-range.ts` `loadRange`. Leave them. |

## Raised beads

| Bead | What |
| --- | --- |
| `karaoke-split-app-setup` (P3) | Split `setup()` in `frontend/js/app.ts` (545 lines) into modules: mixer and key, input (mic and phone), render loop, results, practice |
| `karaoke-split-api-routes` (P3) | Move the song and ingest routes out of `karaoke_app/api.py` (866 lines) into their own `*_routes.py`, and split `get_song`'s lyrics payload into a helper |
| `karaoke-simplify-pitch-detectors` (P3) | Split `detectMpm` (complexity 33) and `detectPitch` (21) into their algorithm steps |
| `karaoke-simplify-lyrics-pick` (P3) | Pull the word-sync preference out of `find_lyrics`, and the fallbacks out of `find_cover`, in `karaoke_app/lookups.py` |
