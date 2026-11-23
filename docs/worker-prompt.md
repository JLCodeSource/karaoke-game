# Worker contract

Every worker session follows this contract and `CLAUDE.md`, which it loads automatically. The coordinator fills
in the task section below and starts the worker with it.

## Your task

- **Bead:** `<bead id>`. Start by running `bd show <bead id>`.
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
2. **Work on your own branch.** Cut it from `dev`, in your own worktree.
3. **Commit in strict red → green → refactor order**, as `CLAUDE.md` describes:
   - A `test:` commit with the failure output in its body comes before every `feat:` or `fix:`.
   - At least one `refactor:` commit.
   - Several small cycles beat one big one.
4. **Finish:**
   - Merge the latest `origin/dev` into your branch. Never rebase: merge commits only.
   - Run the full checks: `pre-commit run --all-files && TEST_EVERYTHING=1 scripts/test-changed.sh`.
   - Push, and open a PR into `dev`.
   - Don't merge the PR: the coordinator reviews and merges it.
5. **When blocked:** write down why, then stop.
   - Don't guess, and don't work around the blocker.
   - Report `blocked` with what would unblock you.

## Your report

End your last message with this report:

```
Task:      <bead id>
Outcome:   done | blocked (<why, and what would unblock it>)
Branch/PR: <branch> / <PR link>
Commits:   <short hash> <subject>, one per line, oldest first
Tests:     <test file::test name>, one per line
New issues: <title — why it matters>, one per line, or "none"
```
