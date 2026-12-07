# Duplication

A copy-paste scan of the Python and TypeScript sources, run on 2026-12-03 against `dev` at `3086a69`
(bead `karaoke-quality-duplication-scan`).

## How to run it

```bash
scripts/quality/duplication.sh                  # clones of 50 tokens or more, then the totals
scripts/quality/duplication.sh --min-tokens 35  # a finer pass; other jscpd options are passed on too
```

- The tool is [jscpd](https://github.com/kucherenko/jscpd), pinned at 5.4.3 in the script. It uses the local Node
  (20 or newer) or the `node:24-slim` image.
- Settings are in `scripts/quality/jscpd.json`: Python and TypeScript only, at least 50 tokens and 5 lines.
- **Left out:** tests (`tests/`, `test_*.py`, `conftest.py`, `*.test.ts`, `frontend/e2e/`), generated or
  third-party code (Alembic `migrations/`, `*.d.ts`, `vendor/`, `node_modules/`, `.venv/`), anything git ignores,
  and symlinks. `shared/` is symlinked into each service, so following symlinks would count every shared file
  once per service.
- The fast CI job prints the same report on every run. It never fails the build.

## Totals

| Pass | Files | Lines | Clones | Duplicated lines | Duplicated tokens |
| --- | --- | --- | --- | --- | --- |
| Python, 50 tokens | 101 | 15,567 | 8 | 100 (0.64%) | 624 (0.56%) |
| TypeScript, 50 tokens | 66 | 8,392 | 1 | 8 (0.10%) | 65 (0.10%) |
| **Both, 50 tokens** | 167 | 23,959 | **9** | **108 (0.45%)** | 689 (0.39%) |
| Both, 35 tokens | 169 | 23,975 | 28 | 251 (1.05%) | 1,476 (0.83%) |
| Tests included, 50 tokens (for comparison) | 480 | 64,571 | 85 | 1,062 (1.64%) | 6,682 (1.32%) |

Duplication is low. Most of what there is sits in one place: the notes and separation services each carry their own
copy of the Redpanda consumer, producer and command-handling plumbing.

## Top clones

Sizes are from the 50-token pass, and from the 35-token pass where marked. The verdict says whether merging the copies
is worth a change of its own; each "yes" has a P3 bead under `karaoke-quality-sweep`.

| # | Copies (file:line) | Size | Kind | Worth merging? |
| --- | --- | --- | --- | --- |
| 1 | `notes_service/notes_command_consumer.py:57` and `separation_service/separation_command_consumer.py:25`, plus three smaller pieces of the same pair (`:45`/`:13`, `:51`/`:19`, `:81`/`:45`, 35-token pass) | 16 lines, 123 tokens; the two classes are near-identical end to end | between services | **Yes**: `karaoke-dedup-command-consumer`. One command consumer in `shared/`, given a name and an optional command filter; the notes one filters to `EXTRACT_MELODY`. |
| 2 | `notes_service/notes_event_producer.py:73` and `separation_service/separation_event_producer.py:63`; also `:23`/`:17`, `:46`/`:42` and `:18`/`:12` | 14 + 18 + 18 + 6 lines, 304 tokens in all | between services | **Yes**: `karaoke-dedup-event-producer`. One producer in `shared/`, generic in the event type, keyed by `song_id`; only the log line differs. |
| 3 | `separation_service/separation_command_handler.py:246`/`:277`, `:257`/`:287`, `:299`/`:316`; `notes_service/notes_command_handler.py:227`/`:254`; across the two handlers `:135`/`:108` and `:102`/`:64` (35-token pass) | 6 to 9 lines each, about 300 tokens in all | inside each service, and between them | **Yes**: `karaoke-dedup-handler-events`. Every status event is built from the command's `song_id`, `user_id`, `request_id` and `version` by hand; one `_emit_status(command, status, ...)` helper per handler removes that. The separation handler also repeats its "emit COMPLETE, then send EXTRACT_MELODY" tail for the already-separated case. The shared handle/PENDING/semaphore skeleton across the two services can follow once 1 and 2 have landed. |
| 4 | `karaoke_app/store.py:58` and `scripts/cover_art.py:15` | 12 lines, 65 tokens | between the game server and a host script | **Yes**: `karaoke-dedup-image-type`. `image_type()` (PNG, JPEG or WebP by magic bytes) is copied whole; it can live once in `shared/` and both import it. |
| 5 | `karaoke_app/store.py:359` and `karaoke_app/store.py:366` | 6 lines, 56 tokens | inside one file | **Yes, small**: `karaoke-dedup-melody-read`. `get_melody` and `get_edited_melody` both do "exists, else None; get; parse JSON" on the melody bucket. One private helper. |
| 6 | `frontend/js/pitch.ts:19` and `frontend/services/pitch-worklet.ts:127` | 8 lines, 65 tokens | player vs its audio worklet | **No.** `rms()` is four lines, and the worklet is deliberately self-contained (no imports) so it loads as one AudioWorklet module. |
| 7 | `karaoke_app/body_limit.py:79` and `karaoke_app/security_headers.py:21` | 7 lines, 61 tokens | ASGI middleware | **No.** The shared part is the standard pure-ASGI `__init__` and "pass non-HTTP scopes through" opening. |
| 8 | `karaoke_app/passkeys_routes.py:242` and `karaoke_app/players_routes.py:307` | 9 lines, 55 tokens | route signatures | **No.** Both account-deletion routes take the same FastAPI dependencies; the deletion itself is already shared (`erase_account`). |
| 9 | `karaoke_app/api.py:613` and `karaoke_app/cover_routes.py:52` (35-token pass) | 7 lines, 48 tokens | two `Status.of(job)` constructors | **No.** Two lines of field copying on two response models. |
| 10 | `karaoke_app/catalog.py:94` and `karaoke_app/catalog.py:116` (35-token pass) | 9 lines, 47 tokens | protocol vs implementation | **No.** The `CatalogLike` protocol restates `Catalog.add`'s signature by design. |
| 11 | `shared/schemas/audio_command.py:23` and `:33` (35-token pass) | 7 lines, 40 tokens | two message schemas | **No, for now.** Same fields, different command enums; a common base model would save five lines and couple two wire formats. |
| 12 | `karaoke_app/performances.py:15`/`singing_queue.py:15`, `host_audit.py:13`/`ratings.py:14`, `shared/interfaces/base_consumer.py:10`/`base_producer.py:17`, `prototypes/pitch/compare.py:200`/`:309`, `frontend/services/frame-capture.ts:15`/`pitch-worklet.ts:272` (35-token pass) | 6 to 12 lines, under 45 tokens each | import blocks, docstrings, a prototype, worklet code | **No.** Import lists and interface docstrings; the prototype is a throwaway. |

## Test setup

Tests are left out of the totals above, but the run with them included shows where test setup is copied:

- `separation_service/tests/test_separation_command_handler.py` repeats its handler-and-fakes setup 13 times
  (for example `:74`, `:201`, `:235`, `:264`, `:933`, `:1077`; up to 33 lines and 170 tokens a copy).
- The player's app tests repeat their page-and-mic harness: `frontend/tests/app-combo.test.ts:12` and
  `app-judgements.test.ts:11` (19 lines, 212 tokens), the same pair in their `-tv` variants (177 tokens), and smaller
  copies in `app-fakemic`, `app-guest` and `app-mic`.
- Smaller ones: `notes_service/tests/test_notes_command_consumer.py:181` and `test_notes_command_handler.py:399`
  (37 lines), `separation_service/tests/test_separation_command_consumer.py:186` and
  `test_separation_command_consumer_simple.py:58` (27 lines), and repeated cases in
  `karaoke_app/tests/test_lyrics_fetch_real.py` and `karaoke_app/tests/shared/test_minio.py`.

**Worth merging**: `karaoke-dedup-test-setup` covers the separation handler fixture and the player's app-test
harness, the two biggest. Merging consumer and producer code (rows 1 and 2) will also merge most of their tests.

## Raised beads

| Bead | What |
| --- | --- |
| `karaoke-dedup-command-consumer` | One shared command consumer for the notes and separation services |
| `karaoke-dedup-event-producer` | One shared, generic event producer for the notes and separation services |
| `karaoke-dedup-handler-events` | Build status events from the command in one helper per command handler |
| `karaoke-dedup-image-type` | One `image_type()` in `shared/` for the game server and the cover-art script |
| `karaoke-dedup-melody-read` | One JSON read helper for the extracted and edited melody in `store.py` |
| `karaoke-dedup-test-setup` | Shared fixtures for the separation handler tests and the player's app tests |
