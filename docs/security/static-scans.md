# Static scans and secret scanning

Bead `karaoke-security-static-scans-in-ci`, part of the security sweep (`karaoke-security-sweep`).
Goal: the cheap automatic checks that catch a security slip before a human has to, and a one-off look at the history.

## What runs where

| Scan | Catches | pre-commit | Fast CI (every PR) | Full CI (dev → main) |
| --- | --- | --- | --- | --- |
| ruff `S` rules (flake8-bandit), in `ruff.toml` | unsafe calls in Python: `subprocess` with a shell, `eval`, weak hashes, `assert` in shipped code, hard-coded passwords | yes (`ruff-check`) | yes (Lint step) | yes |
| gitleaks (`.gitleaks.toml`) | a secret in a commit | yes, on what is staged | yes, on the PR's new commits | yes, on the **whole history** |
| semgrep (`.semgrep/rules.yml`) | what ruff can't see: HTML sinks and dynamic code in the player, `postMessage` to any origin; TLS verification off, unsigned JWTs, wildcard CORS with credentials, pickle/`yaml.load` in Python | no (slow to start) | yes | yes |
| `pip-audit`, `npm audit` | known vulnerabilities in dependencies | no | no | yes |

The split follows the CI rule in `AGENTS.md`: the fast level is one job of a minute or two, so it only gets scans that
take seconds. The audits depend on an advisory database that changes under us, not on the diff, so they run once per
batch. A docs-only or Markdown-only change runs no CI; pre-commit's gitleaks still scans it when it is committed.

## ruff `S` rules

The `S` family was already selected. This bead changed one thing: `S101` (`assert`) was ignored repo-wide, which let an
assert into shipped code unseen (`python -O` strips it). It is now ignored only for tests (pytest rewrites asserts) and
`scripts/` (developer tooling in no image), in `ruff.toml`. The tree had no assert in shipped code, so no code
changed. `tests/test_ruff_config.py` pins it. Every other `S` rule reported nothing, so there are no per-file ignores
to remove later.

## semgrep

Seven rules in `.semgrep/rules.yml`, run from the `semgrep/semgrep` image pinned by digest (the same image locally
and in CI):

```bash
docker run --rm -v "$PWD:/src" -w /src semgrep/semgrep@sha256:6e1b04340e60e910fbb4ddbf3c857ab0918f064417ad5ac530014ccb3cf8c8f1 \
  semgrep scan --config .semgrep/rules.yml --metrics=off --error $(git ls-files '*.py' '*.ts' '*.js' ':!:frontend/vendor')
```

The first run found three `innerHTML` assignments in the player, all for a QR code drawn by our own server (`segno`).
They carry a `nosemgrep` comment with the reason. Building the SVG without `innerHTML` is the proper fix
(`karaoke-security-player-qr-no-innerhtml`). To silence a rule elsewhere, add `// nosemgrep: <rule id>` and say why.

## Secret scan

- **History, once (2026-12-01):** gitleaks v8.30.1 over every commit of every branch, with its default rules. The
  results were triaged by hand and passed to the maintainer; this page deliberately holds no finding. Findings that
  were false positives are in `.gitleaksignore`, by fingerprint (commit, file, rule, line: never the value).
  `.env`, key and certificate files were never committed (checked by file name over the whole history).
- **New commits:** the `gitleaks` pre-commit hook (`pre-commit install` sets it up) and the fast CI step. The CI step
  scans only the PR's commits, so it stays fast and a finding points at the commit that introduced it.
- **If a hit is real:** rotate the secret first, because a pushed commit is public once the repo is. Removing it from
  history is a separate decision, because it rewrites published history.
- **If a hit is a false positive:** add its fingerprint to `.gitleaksignore` with a comment on why, or, for a whole
  class, an `[[allowlists]]` entry in `.gitleaks.toml`. Never blanket-ignore a path that holds real code.
