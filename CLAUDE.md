# Claude instructions

@AGENTS.md

The rules below apply to every session, whether it is the coordinator or a worker. A worker also follows the
contract in `docs/worker-prompt.md`.

## Red, green, refactor: three separate commits

1. **`test: <what>`.** Add a failing test, run it, and paste the failure output into the commit body.
   - It must fail for the right reason: the behaviour is missing, not a typo or a missing import.
2. **`feat: <what>` or `fix: <what>`.** Make the smallest change that makes the test pass.
   - The whole suite must be green.
3. **`refactor: <what>`.** Clean up while the tests stay green. Never skip this step.
   - If the code you just touched needs nothing, look wider: neighbouring modules, shared helpers, duplicated test
     setup. Make that broader refactor in its own commit.

## Rules

- No production code without a failing test that demands it. Never write "tests to follow".
- Never weaken, skip, comment out or delete a test to get to green.
  - If a test is genuinely wrong, fix it in its own `test:` commit.
  - That commit says why it was wrong, with evidence (for example, the real behaviour you observed).
- Several small red/green pairs beat one big one.
- **Coverage:** aim for 95–100% line and branch coverage in every service and in the player.
  - A change must never lower coverage.
  - Code with no tests gets characterisation tests first. These pin down what the code does today, and refactoring
    only starts once they exist.
  - **Characterisation tests are the one exception to red-first.** A `test:` commit that pins behaviour already in
    the code passes on arrival, so it has no failure output.
    - Its body says "Characterisation" and names what it pins.
    - It changes no production code. The one exception is the smallest seam a test needs, which goes in its own
      `refactor:` commit.
    - If pinning shows behaviour that looks wrong, pin it as it is today, note it in the body, and raise a bug bead.
      Fix it later with a normal `test:` + `fix:` pair.
- Before every push, run the full checks: the formatter, the linters with warnings treated as errors, the type
  checks and the whole test suite:

  ```bash
  pre-commit run --all-files && TEST_EVERYTHING=1 scripts/test-changed.sh
  ```

  - `TEST_EVERYTHING=1` runs every service's suite and the player's tests, not just the ones the branch changed.
  - GPU tests take `/tmp/karaoke-gpu.lock`, so a run may wait for another job.
- Docs-only, Markdown-only and beads-only changes don't need the red/green/refactor cycle. They use `docs:` or
  `chore:` commits.

## Commit messages (Conventional Commits)

- **Types:** `test:`, `feat:`, `fix:`, `refactor:`, `docs:`, `chore:`, `ci:`. No other types.
- **Subject:** imperative, at most about 72 characters. For example, `feat: import chosen songs into the catalog`.
- **Body:** says why. A `test:` commit's body includes the failure output.
- **Scope:** one logical change per commit. Never "WIP", "fix stuff" or similar.
- **Work item:** end the body with a `Refs: <bead id>` line (for example, `Refs: karaoke-5zv.3`) whenever the work has a
  bead.

## Branches and merging

- One branch per bead, cut from `dev`. The PR targets `dev`.
- Before pushing for review, bring the branch up to date by merging the latest `origin/dev` into it. Never rebase,
  squash or force-push: published history is never rewritten.

## The coordinator

- **Tasks:** beads (`bd`) is the single source of truth, with each task's dependencies, priority and acceptance
  criteria.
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
