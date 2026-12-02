# Contributing

* Work is tracked in beads (`bd ready` lists what is open; see `AGENTS.md`). One branch per issue, named `beads/<id>` and cut from `dev`; its pull request targets `dev`.
* Read `AGENTS.md`: tests come first (a failing `test:` commit, then `feat:`/`fix:`, then `refactor:`), commits follow
  Conventional Commits, and docs-only changes use `docs:`. Run `pre-commit install` once so those rules are checked.
* Run `make check` while working, and before a pull request `pre-commit run --all-files && TEST_EVERYTHING=1
  scripts/test-changed.sh` (or push with `scripts/push.sh`; see `docs/testing.md`, including the coverage floor). Add or update tests for behaviour you change; frontend logic that does not need a browser belongs in
  a pure module under `frontend/js/` with a test in `frontend/tests/`.
* Merge with a regular merge commit. Do not squash, do not rebase a branch someone else has pulled.
* Keep models small and fast: the reference machine has a 4 GB GPU shared by the separator. A new heavy dependency
  needs an issue and a decision first.
* Fixtures use invented titles, lyrics and song ids, and audio from `shared/utils/synth_clip.py`. Never commit a
  recording or real lyrics, and keep the game working on audio you supply.
* Secrets stay in `.env` (ignored). `.env.example` holds placeholders only.
* Found a security problem? Don't open a public issue: see `SECURITY.md`.
* A new third-party file in the repository needs its licence in `THIRD_PARTY_NOTICES.md` (it must be compatible with AGPL-3.0).
* Testing on a phone? Browsers only allow the microphone on HTTPS or `localhost`: see `docs/https.md`
  (`adb reverse` over USB is the quickest).

## Layout

| Path | Purpose |
|---|---|
| `karaoke_app/` | HTTP API (FastAPI), Postgres catalog, queue, accounts and scores, and static hosting of `frontend/` |
| `separation_service/` | Vocal separation consumer (`split` commands) |
| `notes_service/` | Note extraction consumer (`extract_melody` commands) |
| `shared/` | Schemas, clients, constants, synthetic test audio |
| `frontend/` | Player and entry page (TypeScript compiled by `tsc` to ES modules, tests with `node --test`; see below) |
| `tests/e2e/` | Whole-stack tests on the compose stack |
| `scripts/` | `test-changed.sh`, `push.sh`, the coverage gate and the batch runner |
| `docs/` | Quick start, architecture, API, data model, storage, lyric alignment, testing, batch runner, pitch benchmarks, HTTPS for phones, security notes (`docs/security/`), maintainer settings |
| `ops/` | Helper configuration: the optional `Caddyfile` for HTTPS, the Postgres backup and the data-ownership script |

## The player's TypeScript

* The player (`frontend/js`, `frontend/services`, and its tests) is TypeScript. `frontend/tsconfig.json` is strict; `any` is
  not allowed. Only the browser scripts in `frontend/e2e` stay plain `.mjs` (they run in the Playwright container).
* `tsc` writes each `js/*.ts` module's `.js` next to it, because the pages load `js/*.js` as ES modules. Those generated
  files are not committed: a new module `foo.ts` needs `js/foo.js` added to `frontend/.gitignore`, and is imported as
  `./foo.js` (as TypeScript expects).
* `npm test` (in `frontend/`) builds, then runs `node --test`. `npm run types` only type-checks. The Docker image builds the
  player in its own stage; a checkout needs `npm ci && npm run build` before the pages work.
* A `tests/*.test.ts` file runs directly under Node 24 (which strips the types; keep to
  erasable syntax: no enums or parameter properties), `tsc -p tsconfig.tests.json` type-checks them, and
  `tests/helpers.ts` has the shared fakes (`memoryStorage`, `brokenStorage`, `must`). Import helpers with the `.ts`
  extension and the player's modules with `.js`.
