# Dependencies and base images: audit and policy

Bead `karaoke-security-dependencies-and-images`, part of the security sweep (`karaoke-security-sweep`).
Goal: no known vulnerability in what we ship, base images that can't change unseen, and a rule for who bumps what.

## Audit (2026-12-01)

| Target | Tool | Result |
| --- | --- | --- |
| `uv.lock` (repo scripts), `karaoke_app/`, `notes_service/`, `separation_service/` | `pip-audit` on `uv export --frozen --no-hashes --no-emit-project` | no known vulnerabilities |
| `frontend/package-lock.json` (the player) | `npm audit` | 5 findings, all in dev dependencies (test tooling, never shipped): fixed, 0 left |

Notes:

- `torch` and `torchvision` (separation service) are the `+cpu` builds from PyTorch's own index, which `pip-audit` can't
  look up on PyPI. Watch their security advisories by hand when Dependabot bumps them.
- The player's findings were `cross-spawn` (critical, fixed by `npm audit fix`) and `glob`/`minimatch` under `c8`
  (coverage). `c8` has no release that fixes them, so `frontend/package.json` overrides both to their patched majors.
  Drop the overrides when `c8` ships a release that no longer needs them.
- The player's runtime (what the browser loads) has no npm dependencies at all: `npm audit --omit=dev` was clean.

CI repeats this audit on every dev → main pull request (the `full` job in `.github/workflows/ci.yml`). To run it by hand:

```bash
for dir in . karaoke_app notes_service separation_service; do
  (cd "$dir" && uv export --frozen --no-hashes --no-emit-project -o /tmp/req.txt >/dev/null \
    && uvx pip-audit -r /tmp/req.txt --no-deps --disable-pip)
done
(cd frontend && npm audit)
```

## Base images

Every `FROM` in the three Dockerfiles is pinned to the multi-arch index digest, as `tag@sha256:…`. The tag stays
for humans; the digest is what Docker pulls, so a retagged or tampered image can't arrive unseen. Dependabot's docker
ecosystem keeps opening PRs that bump the digest (and the tag, where its rules allow).

| Image | Used by | Built | Age on 2026-12-01 |
| --- | --- | --- | --- |
| `python:3.15-slim-bookworm` | `karaoke_app` | 2026-11-24 | 7 days |
| `python:3.11-slim-bookworm` | `notes_service`, `separation_service` | 2026-11-24 | 7 days |
| `node:26-slim` | `karaoke_app` (builds the player) | 2026-12-02 | 0 days |

- `node:26-slim` is on a long-term-support line (Node 26, "Lithium"; the even-numbered majors are LTS). It replaced
  `node:25-slim`, a short-lived "current" line, in `karaoke-security-node-image-lts`; a test fails on an odd major.
- The compose files' third-party images (Postgres, MinIO, Redpanda, Caddy) are pinned in the compose files, which
  the infrastructure workers own (`karaoke-security-containers-and-network`).

## Policy

- **Dependabot handles minors and patches.** Its weekly PRs target `dev`, uv updates are grouped, and the fast CI
  must pass. Merge them like any other PR, with a merge commit.
- **A security advisory is not a weekly chore.** If `pip-audit` or `npm audit` reports one (locally or in the
  dev → main CI), fix it in its own `fix:` PR: bump the lock, or pin around it with a reason and a bead to remove the
  pin. The suite stays green.
- **Majors need a plan before they merge.** Dependabot opens them like any other bump, so read the PR before merging.
  A major is anything that changes a data format, an API we call, or the Python/Node line a service runs on. The
  plan is a bead with a test on a copy of the real data. Examples:
  - Postgres 18 → 19 (`pf-bb4`): the data directory can't be reused, so it needs a dump/restore or `pg_upgrade`
    plan, tested on a copy of `/srv/karaoke`. Fast CI passes on it only because tests start with empty volumes.
  - The two ML services stay on Python 3.11 until `onnxruntime` ships wheels for 3.15 (see `.github/dependabot.yml`).
- **Never pin to a mutable tag alone.** A new `FROM` line carries a digest.
