# Agent instructions

This project tracks work in **beads** (`bd`), not GitHub issues. Run `bd prime` for the workflow.

- `bd ready` lists unblocked work; `bd create "Title" -t task -p 2` adds an issue; `bd close <id>` completes one.
- Beads are shared through the `karaoke-beads` repo, not committed with code: `bd dolt push` after creating or closing
  issues (`bd dolt pull` to get others' changes). `.beads/issues.jsonl` is a local export only (ignored by git).
- One branch per issue, cut from `dev`. Open its PR against `dev`; merge with a regular merge commit (never squash,
  never rebase, never force-push). When `dev` holds a batch worth releasing, open one PR from `dev` into `main`: that
  is where the full CI level runs. Dependabot's PRs target `dev` too.
- Test first, and test against the real thing. Unit tests may use the in-memory fakes in `karaoke_app/tests/fakes.py`
  for speed, but anything that talks to MinIO, Redpanda or Postgres also needs a test on the real server
  (`shared/testing/servers.py` starts each once per run; each test gets its own buckets, topics and rows, removed
  when it ends). A fake must behave like the server: `test_real_services.py` checks both the same way.
- Types: `mypy --strict` must pass in every service (`make types-<service>`; settings in each `pyproject.toml`) and in
  `utils/`, `prototypes/` and `tests/e2e/` (`uv run mypy` from the repo root; settings in the root `pyproject.toml`). CI
  fails on any error, so fix them rather than adding `# type: ignore`; libraries without stubs go in the overrides.
  Tests may not use `Any` at all (mypy enforces it): use the real types, a `TypedDict`, or `object`.
- Lint (ruff, `ruff.toml`) includes annotations (ANN), blind excepts (BLE) and exception style (TRY). Catch the errors
  you can handle; a broad `except Exception` belongs only where a loop or a startup chore must keep going, and it logs
  with `logger.exception`. `# noqa` only where nothing else works, with the reason on the same line.
- Test levels: `make check` while working (seconds); `scripts/test-changed.sh` (`make test-changed`) before every
  push, which the pre-push hook runs once `pre-commit install` has set it up. CI's full level is the same script with
  `--images --e2e` in one job, so a change to CI is tested by running that script locally.
- CI minutes cost money (private repos). PRs into `dev` get only the fast level (one job); the full level runs on the
  `dev` -> `main` PR once it is marked ready, so push to that PR as little as possible. Beads-only, Markdown-only and
  docs-only changes run no CI.
- Commit messages: `pre-commit install` also installs a commit-msg hook (`scripts/check_commit_msg.py`, tests in
  `tests/test_check_commit_msg.py`) that enforces the Conventional Commits rules in `CLAUDE.md`: an allowed type, a
  subject of at most 72 characters, no WIP. Merge commits pass.
- Keep the 4 GB RTX A1000 in mind: models must stay small and fast. Only the separator uses the GPU; everything else runs on the CPU.
- Test audio is synthesised (`shared/utils/synth_clip.py`). Never commit recordings, and use invented titles and lyrics in fixtures.
- Never run the full stack on the GPU while another job is: use `flock /tmp/karaoke-gpu.lock <command>` for GPU work.
