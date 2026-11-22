# Contributing

* Work is tracked in beads (`.beads/issues.jsonl`; `bd ready` lists what is open). One branch per issue.
* Run `make lint` and the tests of every part you touched (`make test-<service>`, `make test-frontend`) before a
  pull request. Add or update tests for behaviour you change; frontend logic that does not need a browser belongs in
  a pure module under `frontend/js/` with a test in `frontend/tests/`.
* Merge with a regular merge commit. Do not squash, do not rebase a branch someone else has pulled.
* Keep models small and fast: the reference machine has a 4 GB GPU shared by the separator. A new heavy dependency
  needs an issue and a decision first.
* Fixtures use invented titles, lyrics and song ids, and audio from `shared/utils/synth_clip.py`. Never commit a
  recording or real lyrics, and keep the game working on audio you supply.
* Secrets stay in `.env` (ignored). `.env.example` holds placeholders only.
* Testing on a phone? Browsers only allow the microphone on HTTPS or `localhost`: see `docs/https.md`
  (`adb reverse` over USB is the quickest).

## Layout

| Path | Purpose |
|---|---|
| `karaoke_app/` | HTTP API (FastAPI) and static hosting of `frontend/` |
| `separation_service/` | Vocal separation consumer (`split` commands) |
| `notes_service/` | Note extraction consumer (`extract_melody` commands) |
| `shared/` | Schemas, clients, constants, synthetic test audio |
| `frontend/` | Player and entry page (TypeScript compiled by `tsc` to ES modules, tests with `node --test`; see below) |
| `tests/e2e/` | Whole-stack tests on the compose stack |
| `docs/` | Architecture, API, data model, pitch benchmarks, HTTPS for phones (`docs/https.md`) |
| `ops/` | Helper configuration, e.g. the optional `Caddyfile` for HTTPS |

## The player's TypeScript

* The player is being converted from JavaScript to TypeScript module by module (bead `karaoke-sgq`). `frontend/tsconfig.json`
  is strict; `any` is not allowed.
* `tsc` writes each `js/*.ts` module's `.js` next to it, because the pages load `js/*.js` as ES modules. Those generated
  files are not committed: when you convert `foo.js`, `git mv` it to `foo.ts`, add `js/foo.js` to `frontend/.gitignore`,
  and keep importing it as `./foo.js` (as TypeScript expects). Not yet converted modules stay plain `.js`.
* `npm test` (in `frontend/`) builds, then runs `node --test`. `npm run types` only type-checks. The Docker image builds the
  player in its own stage; a checkout needs `npm ci && npm run build` before the pages work.
* Tests are being converted too: a `tests/*.test.ts` file runs directly under Node 24 (which strips the types; keep to
  erasable syntax: no enums or parameter properties), `tsc -p tsconfig.tests.json` type-checks them, and
  `tests/helpers.ts` has the shared fakes (`memoryStorage`, `brokenStorage`, `must`). Import helpers with the `.ts`
  extension and the player's modules with `.js`.
