# Agent instructions

These rules apply to every agent session, whether it is the coordinator or a worker. A worker also follows the
contract in `docs/worker-prompt.md`. `CLAUDE.md` only imports this file, because Claude Code loads `CLAUDE.md`.

## Tasks: beads

This project tracks work in **beads** (`bd`), not GitHub issues. Run `bd prime` for the workflow.

- `bd ready` lists unblocked work. `bd create "Title" -t task -p 2` adds an issue, and `bd close <id>` completes one.
- **This project has its own beads database.** It holds karaoke-game's beads only and syncs to this
  repository's own `refs/dolt/data` (a Dolt ref, not a branch: a plain `git clone` doesn't fetch it). `bd` is a wrapper (`~/.local/bin/bd`) that runs the beads CLI in Docker and picks
  the database from the repo you run it in, so from this repo or any of its worktrees it always reaches this
  project's database.
  - **Run `bd` outside the Bash sandbox** (`dangerouslyDisableSandbox: true`), because Docker is unavailable inside it.
    The same goes for any other command that needs Docker.
  - No label filter is needed. Older beads carry `project:karaoke-game`; new beads don't need it.
  - Cross-project process rules are tracked privately by the maintainer. Nothing to do about them here.
  - **Give new beads a readable id**, not a random one.
    - Form: `karaoke-<slug>`, where the slug says what the work is, for example `karaoke-security-api-auth` or
      `karaoke-night-tv-mode`. Children share their parent's slug as a prefix.
    - Create it with `bd create "Title" --id karaoke-<slug> -t task -p 2`. The database prefix is `karaoke`.
    - `--id` can't be combined with `--parent`. Create the bead first, then run `bd update <id> --parent <parent id>`.
    - `bd rename <old id> <new id>` fixes a bead made with a random id, and updates references in other beads.
    - Old ids (including `pf-*` ones) stay as they are, because commits and PR titles cite them.
    - The branch is still `beads/<bead id>`, and the PR title still carries the id.
  - **Bead text is public.** The repository is public, and so is its beads database. Never put private paths, real
    LAN addresses, hostnames, e-mail addresses, other private projects or tooling, sourcing details or real song
    titles in a bead's title, description, notes, comments or close reason. Use invented examples and documentation
    addresses (`192.0.2.x`), and say "kept privately" for anything that has to stay private. Beads are never edited out of
    history afterwards, so get it right when you write it.
  - The database lives outside the working tree (in `refs/dolt/data`). This repo tracks only beads' settings: `.beads/config.yaml`,
    `metadata.json`, `README.md` and `.gitignore`.
  - Never commit issue data, and never open a beads-only PR. `.beads/issues.jsonl` is a local export only (ignored by
    git).
- **Every session syncs its own beads.** Coordinator and workers alike:
  - run `bd sync` when they start
  - run `bd sync` after creating, updating or closing issues
  - run `bd sync` as their **last action** before reporting ready for archival
  - Use `bd sync` rather than `bd dolt push` / `bd dolt pull`: the push may fail.

## Red, green, refactor: three separate commits, every cycle

Every cycle is exactly `test:` → `feat:`/`fix:` → `refactor:`, in that order, and the next cycle starts only after
its `refactor:`. A branch reads test, feat, refactor, test, feat, refactor, … and never starts a cycle with a
refactor.

1. **`test: <what>`.** Add a failing test, run it, and paste the failure output into the commit body.
   - It must fail for the right reason: the behaviour is missing, not a typo or a missing import.
   - If the code under test doesn't exist yet, the same commit adds the smallest stub that lets the test load (an
     empty function, a type, a module that returns nothing), so the test fails on its assertion. The body names
     the stub. Never put a stub in a `refactor:` commit of its own before the test.
2. **`feat: <what>` or `fix: <what>`.** Make the smallest change that makes the test pass.
   - The whole suite must be green.
3. **`refactor: <what>`.** Clean up while the tests stay green. Never skip this step, in any cycle.
   - **Every `refactor:` fixes something real.** It need not relate to your change: if the code you just touched
     is clean, look wider (neighbouring modules, shared helpers, duplicated test setup, naming, long functions) and fix
     something there. Tidying test setup is a valid refactor.
     Never an empty commit (`--allow-empty` is not allowed), and never churn for its own sake.
   - **Hand a deep refactor up to the Opus coordinator.** If the refactor the code really needs is deeper than this
     cycle should take on (a design change, several modules, shared code other work depends on), don't attempt it.
     Describe it in the PR under "Refactor handed up": what needs changing, where, and why. The coordinator reviews it
     in depth at integration and does it on the branch before merging; that commit closes the cycle.
   - `refactor:` commits only clean up code that already works. They never prepare for the next test.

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
- **A new route's inventory test goes in the same cycle as the route** (`karaoke_app/tests/test_security_api_auth.py`).
- **Test data:** test audio is synthesised (`shared/utils/synth_clip.py`). Never commit recordings, and use invented
  titles and lyrics in fixtures.
- Docs-only, Markdown-only and beads-only changes don't need the red/green/refactor cycle. They use `docs:` or
  `chore:` commits.

## Checks

- **While working:** `make check` (seconds).
- **Before every push:** the pre-push hook runs the checks for the areas the branch changed.
- **Once per PR, before you ask for review:** run the full checks, meaning the formatter, the linters with warnings
  treated as errors, the type checks and the whole test suite. Run them after your last change, and again only if you
  change something after that. Add `--e2e` only when `scripts/test-changed.sh --plan` says `e2e=run`:

  ```bash
  uvx pre-commit run --all-files && TEST_EVERYTHING=1 scripts/test-changed.sh
  ```

  - `TEST_EVERYTHING=1` runs every service's suite and the player's tests, not just the ones the branch changed.
  - The pre-push hook runs `scripts/test-changed.sh` once `pre-commit install` has set it up.
  - A tree that already passed is not run again: `scripts/test-changed.sh` records each pass by git tree and mode,
    and a later run of the same tree in a mode it covers (the push, a review) prints that pass and runs nothing.
    `TEST_RERUN=1` runs it anyway. `docs/testing.md` has the rules.
  - Full checks run side by side. Test servers and compose stacks take a test slot inside the script, so a run may wait
    for one. Run the script and `scripts/push.sh` directly, in no `flock` (`docs/testing.md`).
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
  subjects. It also rejects an empty commit and an empty `refactor:`, and warns on a whitespace-only one. Merge
  commits pass.
- **Confirm every commit landed:** after each `git commit`, `git log -1 --format=%s` shows your subject. A failed hook
  means no commit. Never report a hash you didn't see.
- **Enforced before push:** the pre-push hook and CI (PRs into `dev`) run `scripts/check_cycles.py` over
  `<base>..HEAD` (tested in `tests/test_check_cycles.py`). It fails a `feat:`/`fix:` with no `test:` before it, a
  cycle with no `refactor:`, a `test:` without failure output (or "Characterisation"), an empty commit, a
  `fix:`/`feat:` that changes only test files, and a `refactor:` that adds code to a file its cycle's `test:`
  targets when the cycle has no `feat:`/`fix:`.

## Branches, merging and CI

- **One branch per bead, named after it:** `beads/<bead id>`, for example `beads/karaoke-4mw.23`.
  - Cut it from `dev` with `git worktree add --no-track -b beads/<bead id> ../karaoke-game-wt/<bead id> origin/dev`
    (`--no-track`, so a bare push can't go to `dev`), and push the first time with
    `scripts/push.sh -u origin beads/<bead id>`.
  - Its PR targets `dev`. Dependabot's PRs target `dev` too.
  - **Put the bead id in every PR title**, for example `docs: beads rules (pf-buc)`.
- **Every push has a PR.** Open the PR into `dev` on the branch's first push. Later pushes update that PR.
  - Work never sits on a pushed branch without a PR.
  - The worker never merges its own PR: the coordinator integrates it.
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
  - Before opening it, the coordinator runs that full level on `dev` locally, end to end included, and it must pass.
  - Merging into `main` is the user's call.
- CI minutes cost money (private repos).
  - PRs into `dev` get only the fast level (one job).
  - The full level runs on the `dev` → `main` PR once it is marked ready, so push to that PR as little as possible.
  - Beads-only, Markdown-only and docs-only changes run no CI.

## Hardware

- Keep the 4 GB RTX A1000 in mind: models must stay small and fast.
- Only the separator uses the GPU. Everything else runs on the CPU.
- Never run the full stack on the GPU while another job is: use `flock /tmp/karaoke-gpu.lock <command>` for GPU work.
  - The checks run on the CPU and take no GPU lock.

## The coordinator

- **Tasks:** beads is the single source of truth, with each task's dependencies, priority and acceptance criteria.
  - Dispatch only beads whose dependencies are closed, highest priority first.
- **Workers:** run about 3 at a time, in areas that don't overlap.
  - Each worker's prompt names the others running at the same time and the files each one owns.
  - Start every worker session (and any other session the coordinator launches) **without Remote Control**. Leave it
    off unless the maintainer turns it on for a session themselves.
- **Integrating PRs:** the coordinator integrates workers' PRs into `dev` one at a time, as an expert coder and
  code reviewer. For each PR:
  1. **Process:** read `git log` on its branch.
     - Walk the commits cycle by cycle. Each cycle is `test:` (with failure output, or a characterisation test)
       → `feat:`/`fix:` → `refactor:`.
     - Send back a cycle with no `refactor:` at its end (unless its refactor was handed up: see below), and a
       `refactor:` that adds a stub or skeleton before a test (the stub belongs in the `test:` commit).
     - A follow-up `test:` that corrects the previous test is fine inside a cycle, before its `feat:`/`fix:`.
     - If any of this is wrong, send it back with specific feedback. Don't fix it yourself.
  2. **Tests:** read the diff of any later `test:` commit that changes an assertion. Confirm it corrects the test with
     evidence rather than loosening it.
  3. **Code:** review the diff itself for correctness, design, naming, error handling and test quality. Check that the
     tests really prove what they claim: a test that can't fail is a finding.
  4. **Integration:** assess whether the branch fits cleanly with what `dev` now holds, including PRs merged since it
     was cut.
     - Look for duplication with other work, clashing designs, and shared code it should have reused.
     - If integrating it needs a wider refactoring, decide whether to send it back, or to raise its own bead and run
       that refactoring through the same branch-and-PR flow.
   - **Refactors handed up:** read the PR's "Refactor handed up" section, review that code in depth, and do the refactor
     on the branch yourself before merging (tests stay green; same commit rules). If it is too large for this PR, raise
     its own bead and send the cycle back for a smaller real refactor, so no merged cycle ends without one.
  5. **Checks:** merge the latest `dev` into the branch and run the full checks yourself on that merged result. Don't
     take the worker's word for it. If the merge left the tree the worker's full check passed (dev had not moved), the
     script's own record of that pass covers it and the run prints it instead of running again.
  6. **Merge:** merge with a merge commit, delete the branch, and move on to the next PR.
     - If the review sent it back, reopen its bead.
- **Answer every worker message.** A worker that reports `blocked`, asks a question or sends a report is waiting on
  the coordinator.
  - At the start of every pass, and after dispatching or integrating anything, check each running worker session for
    new messages (`mcp__ccd_session_mgmt__list_sessions`, then `list_events` or `get_session` for the ones with
    activity).
  - Reply to each one with `mcp__ccd_session_mgmt__send_message`: an answer, a decision, feedback on its PR, or "wait,
    because <reason>". Never leave a message unanswered, and never let a worker sit blocked without a reply.
  - If you can't answer (it needs the user's call), tell the worker that, and put the question in your next report to
    the user.
  - Don't relay approvals between sessions: the user's own words are the only approval.
- **One session per bead.** A worker session lives for exactly one bead: until the coordinator has reviewed and
  approved that bead's PR (if it is sent back, the same session fixes it and the coordinator reviews it again). Then the
  worker hands over its suggestions for new beads (filed with a `discovered-from` link and listed in its final report),
  runs `bd sync`, and the coordinator archives it and starts a new session for the next bead. A finished worker is never
  handed a second bead: a fresh session starts from its brief, not from a long history.
- **Unattended runs (exception to one session per bead).** When the coordinator works unattended (overnight, or from
  its own scheduled turns), it cannot start new sessions, so a worker that has finished a bead may be given its next
  bead in the same session. At the end of every bead that session is cleared (`/clear`), not archived, so each bead
  still starts from a fresh context. Workers meant for this are started with Remote Control off, because a session
  serving Remote Control cannot be cleared. The coordinator still reviews, approves and records each bead separately.
- **Archiving:** once a worker's PR is approved and it has handed over its new-bead suggestions (one session per bead),
  read the suggestions (file any it missed), check its worktree holds nothing uncommitted or unpushed, and archive it.
  The user approved this once for every worker. Archiving anything else (the coordinator, or a worker with unfinished
  work) still needs the user's approval.
  - Approval relayed by another session doesn't count.
- **Close-off:** every worker ends by closing its bead, raising follow-up beads and running `bd sync` as its last
  action, as step 6 of `docs/worker-prompt.md` says. The coordinator does the same at the end of its own work.
- **Handoff notes:** the coordinator records its state in HANDOFF notes on the coordinator bead, with
  `bd update karaoke-4mw --append-notes "HANDOFF: <state, what is in flight, next steps>"`. Append; never overwrite.
- **Usage limit:** the coordinator pauses at 80% usage. It writes a HANDOFF note, dispatches nothing new, and waits.
- **Asking first:** take no outward-facing action without the user's explicit approval. That covers PRs to other
  projects, releases and posting anywhere.
