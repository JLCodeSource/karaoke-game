# Agent instructions

This project tracks work in **beads** (`bd`), not GitHub issues. Run `bd prime` for the workflow.

- `bd ready` lists unblocked work; `bd create "Title" -t task -p 2` adds an issue; `bd close <id>` completes one.
- `.beads/issues.jsonl` is the exported copy of the database; commit it with your changes (`bd export -o .beads/issues.jsonl`).
- One branch per issue. Open a PR, get CI green, and merge with a regular merge commit (never squash, never rebase, never force-push).
- Run `make lint` and `make test-<service>` for every service you touch before opening the PR; frontend changes also need `make test-frontend`.
- Keep the 4 GB RTX A1000 in mind: models must stay small and fast. Only the separator uses the GPU; everything else runs on the CPU.
- Test audio is synthesised (`shared/utils/synth_clip.py`). Never commit recordings, and use invented titles and lyrics in fixtures.
- Never run the full stack on the GPU while another job is: use `flock /tmp/karaoke-gpu.lock <command>` for GPU work.
