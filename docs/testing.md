# Testing and the coverage gate

`scripts/test-changed.sh` is the one entry point: the pre-push hook runs it, and CI's full job runs it with
`--images --e2e`. It lints, type-checks and tests whatever the branch changed (`TEST_EVERYTHING=1` runs it all), on
real servers (one MinIO, one Redpanda, and karaoke_app's own Postgres).

## What a run compares against, and running twice at once

- **Base.** A run diffs against `origin/dev` (`BASE=<ref>` overrides it), so a branch cut from `dev`, or a push into
  `dev`, runs only the areas it changed. The full level (`--images` or `--e2e`, as CI runs it on the `dev` → `main` PR)
  diffs against `origin/main`. `scripts/test-changed.sh --plan` prints the base, the compose project and the areas
  without running anything.
- **Parallel worktrees.** Each run gets its own compose project (`karaoke-ci-<worktree>-<pid>-<n>`) and its own throwaway
  MinIO and Redpanda on free ports. The e2e stack publishes fixed host ports, so e2e runs take turns on
  `/tmp/karaoke-e2e.lock`; the GPU suites already take turns on `/tmp/karaoke-gpu.lock`.

## Pushing when the checks are slow

git runs the pre-push hook with its connection to GitHub open, and GitHub drops an idle connection, so a hook that runs
for more than a few minutes makes the push fail after the checks passed. Use `scripts/push.sh` (the arguments are
`git push`'s): it runs the checks first, before any connection exists, then pushes with an SSH keepalive. A passed run is
recorded for the commit and level, so the hook then returns at once. Any edit or new commit invalidates the record.
Plain `git push` still works; for a long run, set the keepalive once:
`git config core.sshCommand "ssh -o ServerAliveInterval=30 -o ServerAliveCountMax=40"`.

## Reading the coverage report

Every suite it runs is measured for **line** and **branch** coverage, and the last section prints one line per area:

```
area                    line   branch   baseline line   branch
karaoke_app            95.9%    89.3%           95.9%    89.3%
player                 59.2%    84.4%           59.2%    84.4%
```

- **karaoke_app, notes_service, separation_service:** pytest-cov, with the settings in `[tool.coverage]` of each
  service's `pyproject.toml`. Test code (`tests/`, `test_*.py`, `conftest.py`, `shared/testing/`) isn't counted. The
  real-server tests run in the same pytest session, so they count.
- **player:** `npm run coverage` in `frontend/` (c8 over node's test runner). Every module under `frontend/js` and
  `frontend/services` counts, whether a test loads it or not: one that no test loads shows as 0%, and the gate fails if
  a module is missing from the report altogether. A module that isn't loaded has no known branches, so it adds nothing
  to the **branch** figure until a test loads it. Read the branch figure together with the line figure.
- Only the areas that ran are reported and gated. `TEST_EVERYTHING=1` reports all four.

## The baseline

`coverage-baseline.json` holds the committed floor for each area (`line` and `branch`, in percent). The script fails
when an area measures below its floor on either figure, and when an area has no floor. It is a ratchet: the floor only
goes up, towards the 95-100% target.

`tests/test_coverage_gate.py` proves the failure (a drop in line coverage, a drop in branch coverage, an area with no
baseline, a player module missing from the report), and runs in CI's fast job and whenever `scripts/` or `tests/`
change.

## Raising the baseline

A change that adds tests raises the floor in the same PR:

```bash
COVERAGE_UPDATE=1 TEST_EVERYTHING=1 scripts/test-changed.sh
```

Commit the changed `coverage-baseline.json` with the tests that earned it (`chore: raise the coverage baseline`).
`COVERAGE_UPDATE=1` raises areas it measured and never lowers one. Never edit a floor down by hand to get a change
through: add the missing tests instead. A real, justified reduction (for example, deleting a well-tested module) needs a
`test:` or `docs:` commit that says why.

Run it on a quiet machine with all suites: a partial run only updates the areas it ran.
