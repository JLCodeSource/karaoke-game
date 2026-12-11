# Worker contract

Every worker session follows this contract and `AGENTS.md`, which it loads automatically (through `CLAUDE.md`).
The coordinator fills in the task section below and starts the worker with it.

## Your task

- **Bead:** `<bead id>`. Start by running `bd sync`, then `bd show <bead id>`.
  Run `bd` (and anything else that needs Docker) outside the Bash sandbox, with `dangerouslyDisableSandbox: true`.
  `bd` reaches this project's own beads database from any worktree. Give each new bead a readable id with
  `--id karaoke-<slug>` (see `AGENTS.md`). Run `bd sync` again after you create, update or close a bead.
  **Bead text is public**: no private paths, real addresses, other projects, sourcing details or real song titles
  in a bead (see `AGENTS.md`).
- **Goal:** `<one sentence>`
- **Acceptance criteria:**
  - `<testable criterion>`
  - `<testable criterion>`
- **Files and areas you own:** `<paths>`
- **Running alongside you:** `<worker name>` owns `<paths>`, and `<worker name>` owns `<paths>`. Don't touch their
  files.

## How you work

1. **Own exactly this task.** Don't widen its scope.
   - Anything you find outside it goes into your report as a new issue. Don't fix it.
2. **Work on your own branch, `beads/<bead id>`.** Cut it from `dev`, in your own worktree:
   `git worktree add --no-track -b beads/<bead id> ../karaoke-game-wt/<bead id> origin/dev`.
   - Always `--no-track`: without it the branch's upstream is `origin/dev`, and a bare push would go to `dev`.
   - Never switch branches in the main checkout.
3. **Commit in strict red → green → refactor order**, as `AGENTS.md` describes
   (a docs-only, Markdown-only or beads-only task uses `docs:` or `chore:` commits instead):
   - Every cycle is `test:` → `feat:`/`fix:` → `refactor:`, so the branch reads test, feat, refactor, test, feat,
     refactor, …
   - The `test:` commit has the failure output in its body, and carries any stub the test needs to load.
     Never commit a stub or skeleton as a `refactor:` before its test.
   - Every cycle ends with a `refactor:` that fixes something real, even if it is unrelated to your change (look
     wider when your code is clean). Never use `--allow-empty`, and never churn.
   - If the refactor the code needs is deeper than this task should take on, hand it up instead: describe it in the PR
     under "Refactor handed up" (what, where and why). The Opus coordinator reviews it in depth and does it on the
     branch before merging.
   - Several small cycles beat one big one.
   - **Confirm every commit landed.** After each `git commit`, run `git log -1 --format=%s`: it must show your subject.
     A failed pre-commit or commit-msg hook means there is no commit, and the next `git commit` would sweep the
     failed change in under the wrong label (that is how a feature once went in as a `refactor:`). Read the hook's
     whole output, not its tail. Never report a hash you didn't see in `git log`.
   - **Commit checks that catch slips before you push:**
     - The commit-msg hook rejects an empty commit and an empty `refactor:`, and warns on a whitespace-only one.
     - The pre-push hook runs `python3 scripts/check_cycles.py` (CI runs it on PRs into `dev`). It fails a `feat:`/`fix:`
       with no `test:` before it, a cycle with no `refactor:`, a `test:` with no failure output (or "Characterisation"),
       an empty commit, a `fix:`/`feat:` that changes only test files (a `refactor:` of test setup is fine), and a `refactor:` that adds code to the file its cycle's
       `test:` targets when the cycle has no `feat:`/`fix:`. Run it yourself any time: `python3 scripts/check_cycles.py`.
     - History you pushed is never rewritten, so run it before the first push.
   - **A new route keeps its inventory test in the same cycle.** The `test:` that demands a route also updates the
     route inventory (`INVENTORY` in `karaoke_app/tests/test_security_api_auth.py`), so the inventory test fails
     for the new route in that `test:` and goes green with the `feat:`. Never add the entry in a later commit.
4. **Finish:**
   - Merge the latest `origin/dev` into your branch. Never rebase: merge commits only.
   - Run the full checks once per PR, after your last change: `uvx pre-commit run --all-files && TEST_EVERYTHING=1 scripts/test-changed.sh`
     (plus `--e2e` when `scripts/test-changed.sh --plan` says `e2e=run`). Earlier pushes rely on the pre-push hook's
     run of the changed areas. Run the full set again only if you change something after it passed. Use a private
     `TMPDIR` that you delete afterwards:
     `scratch=$(mktemp -d) && export TMPDIR=$scratch && trap 'rm -rf -- "$scratch"' EXIT`. Delete the variable that
     `mktemp` filled, never `$TMPDIR`: at exit that may name `/tmp` itself, and everything of yours in it goes.
     A pass is recorded for the tree, so the push afterwards (and the coordinator's review, if dev has not moved) prints
     that pass and runs nothing. Say in the PR which commit the full check passed on.
   - Push (`scripts/push.sh`; the first push is `scripts/push.sh -u origin beads/<bead id>`), and open a PR into `dev` on the first push, with the bead id in the PR title (for
     example `docs: beads rules (pf-buc)`). Every later push updates that PR, so pushed work always has a
     PR.
   - Don't merge the PR: the coordinator reviews and integrates it.
   - **Container changes run e2e.** If your branch changes `docker-compose*.yml`, a `*/Dockerfile`, `ops/`,
     `.env.example` or `tests/e2e/`, `scripts/test-changed.sh` runs the e2e pipeline by itself (real images, audio
     through the real containers), and so does CI on your PR into `dev`. Don't skip it or push without a pass: a
     read-only-container change once passed the fast checks and broke separation, and only e2e catches that.
     `scripts/test-changed.sh --plan` says `e2e=run` when it will (`docs/testing.md`).
   - Run `scripts/test-changed.sh` and `scripts/push.sh` directly, in no `flock`. Full checks from several worktrees run
     side by side: the script takes one of the machine's test slots itself, only around the sections that start test
     servers or compose stacks, so a run may print that it is waiting for one (`docs/testing.md`). The checks run on the
     CPU and take no GPU lock.
5. **When blocked:** write down why, then stop.
   - Send the coordinator a message saying so. It answers every worker message, so wait for the reply: it may say
     how to carry on.
   - Don't guess, and don't work around the blocker.
   - Report `blocked` with what would unblock you.
6. **Close off before you report.**
   - Finish or close anything you opened: the bead (`bd close`), scratch files (your private `TMPDIR`), test servers
     and background jobs.
   - Raise follow-up beads for anything worth doing later:
     - improvements to the system or the platform
     - wider refactorings you spotted that warrant a bigger change
     - gaps in test coverage
     - out-of-scope bugs
   - Give each follow-up bead a priority, labels, and a dependency where it needs another bead first.
   - Your **last action** is `bd sync`, so the closed bead and your new beads reach everyone.
   - Then send your report to the coordinator, and say that you are ready for archival.
   - Never archive yourself. The coordinator archives you once the user approves.

## Your report

End your last message with this report:

```
Task:      <bead id>
Outcome:   done | blocked (<why, and what would unblock it>)
Branch/PR: <branch> / <PR link>
Commits:   <short hash> <subject>, one per line, oldest first
Tests:     <test file::test name>, one per line
Coverage:  <the area you changed: coverage before -> after>
New beads: <id> <title — why it matters>, one per line, or "none"
Refactor handed up: <what, where and why>, or "none"
Closed off: <bead closed, beads pushed, scratch and servers cleaned up>
Ready for archival: yes | no (<what is left>)
```
