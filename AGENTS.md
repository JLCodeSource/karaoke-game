# Agent instructions

This project tracks work in **beads** (`bd`), not GitHub issues. Run `bd prime` for the workflow.

- `bd ready` lists unblocked work; `bd create "Title" -t task -p 2` adds an issue; `bd close <id>` completes one.
- `.beads/issues.jsonl` is the exported copy of the database; commit it with your changes (`bd export -o .beads/issues.jsonl`).
- One branch per issue. Open a PR, get CI green, and merge with a regular merge commit (never squash, never rebase, never force-push).
- Test first, and test against the real thing. Unit tests may use the in-memory fakes in `karaoke_app/tests/fakes.py`
  for speed, but anything that talks to MinIO, Redpanda or Postgres also needs a test on the real server
  (`karaoke_app/tests/services.py` starts each once per run; each test gets its own buckets, topics and rows, removed
  when it ends). A fake must behave like the server: `test_real_services.py` checks both the same way.
- Types: `mypy --strict` must pass in every service (`make types-<service>`; settings in each `pyproject.toml`). CI
  fails on any error, so fix them rather than adding `# type: ignore`; libraries without stubs go in the overrides.
  Tests may not use `Any` at all (mypy enforces it): use the real types, a `TypedDict`, or `object`.
- Lint (ruff, `ruff.toml`) includes annotations (ANN), blind excepts (BLE) and exception style (TRY). Catch the errors
  you can handle; a broad `except Exception` belongs only where a loop or a startup chore must keep going, and it logs
  with `logger.exception`. `# noqa` only where nothing else works, with the reason on the same line.
- Test levels: `make check` while working (seconds); `scripts/test-changed.sh` (`make test-changed`) before every
  push, which the pre-push hook runs once `pre-commit install` has set it up; `make e2e` when the pipeline changed.
- CI minutes cost money (private repos). Open PRs as drafts: drafts get only the fast level (one job). Mark the PR
  ready when it is done, which runs the full level once; avoid pushing to a ready PR more than needed. Beads-only,
  Markdown-only and docs-only changes run no CI.
- Keep the 4 GB RTX A1000 in mind: models must stay small and fast. Only the separator uses the GPU; everything else runs on the CPU.
- Test audio is synthesised (`shared/utils/synth_clip.py`). Never commit recordings, and use invented titles and lyrics in fixtures.
- Never run the full stack on the GPU while another job is: use `flock /tmp/karaoke-gpu.lock <command>` for GPU work.
