# Agent instructions

These rules apply to every agent session, whether it is the coordinator or a worker. A worker also follows the
contract in `docs/worker-prompt.md`. `CLAUDE.md` only imports this file, because Claude Code loads `CLAUDE.md`.

## Tasks: beads

This project tracks work in **beads** (`bd`), not GitHub issues. Run `bd prime` for the workflow.

- `bd ready` lists unblocked work. `bd create "Title" -t task -p 2` adds an issue, and `bd close <id>` completes one.
- Beads are shared through the `karaoke-beads` repo and are never committed with code.
  - Run `bd dolt push` after creating or closing issues, and `bd dolt pull` to get others' changes.
  - `.beads/issues.jsonl` is a local export only (ignored by git).

## Red, green, refactor: three separate commits

1. **`test: <what>`.** Add a failing test, run it, and paste the failure output into the commit body.
   - It must fail for the right reason: the behaviour is missing, not a typo or a missing import.
2. **`feat: <what>` or `fix: <what>`.** Make the smallest change that makes the test pass.
   - The whole suite must be green.
3. **`refactor: <what>`.** Clean up while the tests stay green. Never skip this step.
   - If the code you just touched needs nothing, look wider: neighbouring modules, shared helpers, duplicated test
     setup. Make that broader refactor in its own commit.

## Tests

- No production code without a failing test that demands it. Never write "tests to follow".
- Never weaken, skip, comment out or delete a test to get to green.
  - If a test is genuinely wrong, fix it in its own `test:` commit.
  - That commit says why it was wrong, with evidence (for example, the real behaviour you observed).
- Several small red/green pairs beat one big one.
- **Test against the real thing.**
  - Unit tests may use the in-memory fakes in `karaoke_app/tests/fakes.py` for speed.
  - Anything that talks to MinIO, Redpanda or Postgres also needs a test on the real server.
    `shared/testing/servers.py` starts each server once per run. Each test gets its own buckets, topics and rows,
    removed when it ends.
  - A fake must behave like the server: `test_real_services.py` checks both the same way.
- **Coverage:** aim for 95–100% line and branch coverage in every service and in the player.
  - `scripts/test-changed.sh` reports coverage per area and fails when any area falls below `coverage-baseline.json`.
    `docs/testing.md` says how to raise the baseline.
  - A change must never lower coverage.
  - Code with no tests gets characterisation tests first. These pin down what the code does today, and refactoring
    only starts once they exist.
- **Characterisation tests are the one exception to red-first.** A `test:` commit that pins behaviour already in the
  code passes on arrival, so it has no failure output.
  - Its body says "Characterisation" and names what it pins.
  - It changes no production code. The one exception is the smallest seam a test needs, which goes in its own
    `refactor:` commit.
  - If pinning shows behaviour that looks wrong, pin it as it is today, note it in the body, and raise a bug bead.
    Fix it later with a normal `test:` + `fix:` pair.
- **Test data:** test audio is synthesised (`shared/utils/synth_clip.py`). Never commit recordings, and use invented
  titles and lyrics in fixtures.
- Docs-only, Markdown-only and beads-only changes don't need the red/green/refactor cycle. They use `docs:` or
  `chore:` commits.

## Checks

- **While working:** `make check` (seconds).
- **Before every push:** run the full checks, meaning the formatter, the linters with warnings treated as errors, the
  type checks and the whole test suite:

  ```bash
  pre-commit run --all-files && TEST_EVERYTHING=1 scripts/test-changed.sh
  ```

  - `TEST_EVERYTHING=1` runs every service's suite and the player's tests, not just the ones the branch changed.
  - The pre-push hook runs `scripts/test-changed.sh` once `pre-commit install` has set it up.
  - GPU tests take `/tmp/karaoke-gpu.lock`, so a run may wait for another job.
- **Types:** `mypy --strict` must pass in every service and in `utils/`, `prototypes/`, `scripts/`, `tests/e2e/` and `tests/test_coverage_gate.py`.
  - Per service: `make types-<service>`, with settings in each `pyproject.toml`. Repo scripts: `uv run mypy` from the
    repo root, with settings in the root `pyproject.toml`.
  - CI fails on any error, so fix them rather than adding `# type: ignore`. Libraries without stubs go in the
    overrides.
  - Tests may not use `Any` at all (mypy enforces it): use the real types, a `TypedDict`, or `object`.
- **Lint:** ruff (`ruff.toml`), including annotations (ANN), blind excepts (BLE) and exception style (TRY).
  - Catch the errors you can handle.
  - A broad `except Exception` belongs only where a loop or a startup chore must keep going, and it logs with
    `logger.exception`.
  - `# noqa` only where nothing else works, with the reason on the same line.

## Commit messages (Conventional Commits)

- **Types:** `test:`, `feat:`, `fix:`, `refactor:`, `docs:`, `chore:`, `ci:`. No other types.
- **Subject:** imperative, at most about 72 characters. For example, `feat: import chosen songs into the catalog`.
- **Body:** says why. A `test:` commit's body includes the failure output, unless it is a characterisation test.
- **Scope:** one logical change per commit. Never "WIP", "fix stuff" or similar.
- **Work item:** end the body with a `Refs: <bead id>` line (for example, `Refs: karaoke-5zv.3`) whenever the work
  has a bead.
- **Enforced:** `pre-commit install` also installs a commit-msg hook (`scripts/check_commit_msg.py`, tested in
  `tests/test_check_commit_msg.py`). It checks the allowed types, a subject of at most 72 characters and no WIP
  subjects. Merge commits pass.

## Branches, merging and CI

- One branch per bead, cut from `dev`. The PR targets `dev`. Dependabot's PRs target `dev` too.
- Before pushing for review, bring the branch up to date by merging the latest `origin/dev` into it.
- Merge with a regular merge commit. Never rebase, squash or force-push: published history is never rewritten.
- **Delete a branch once its PR is merged.** Whoever merges does the clean-up straight away:
  - the remote branch: `git push origin --delete <branch>`
  - the worktree: `git worktree remove <path>`
  - the local branch: `git branch -d <branch>`
  - Never delete `main`, `dev`, or a branch whose PR is still open. `git branch -d` refuses an unmerged branch, so
    never force it with `-D`.
- When `dev` holds a batch worth releasing, open one PR from `dev` into `main`. That's where CI's full level runs:
  `scripts/test-changed.sh --images --e2e` in one job. A change to CI is tested by running that script locally.
- CI minutes cost money (private repos).
  - PRs into `dev` get only the fast level (one job).
  - The full level runs on the `dev` → `main` PR once it is marked ready, so push to that PR as little as possible.
  - Beads-only, Markdown-only and docs-only changes run no CI.

## Hardware

- Keep the 4 GB RTX A1000 in mind: models must stay small and fast.
- Only the separator uses the GPU. Everything else runs on the CPU.
- Never run the full stack on the GPU while another job is: use `flock /tmp/karaoke-gpu.lock <command>` for GPU work.

## The coordinator

- **Tasks:** beads is the single source of truth, with each task's dependencies, priority and acceptance criteria.
  - Dispatch only beads whose dependencies are closed, highest priority first.
- **Workers:** run about 3 at a time, in areas that don't overlap.
  - Each worker's prompt names the others running at the same time and the files each one owns.
- **Reviewing a finished worker, before accepting its work:**
  1. Read `git log` on its branch.
     - Each `feat:`/`fix:` must come after a `test:` commit that has failure output.
     - A `refactor:` commit must exist.
     - If either is wrong, send it back with specific feedback. Don't fix it yourself.
  2. Read the diff of any later `test:` commit that changes an assertion. Confirm it corrects the test with evidence
     rather than loosening it.
  3. Run the full checks yourself on the merged result. Don't take the worker's word for it.
  4. Only then close the bead, and tell the user the worker is ready for archival.
     - Archive it only once the user approves.
- **Close-off:** every worker ends by closing what it opened, raising follow-up beads and pushing beads, as step 6 of
  `docs/worker-prompt.md` says. The coordinator does the same at the end of its own work.
- **Asking first:** take no outward-facing action without the user's explicit approval. That covers PRs to other
  projects, releases and posting anywhere.
