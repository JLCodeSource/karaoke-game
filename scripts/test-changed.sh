#!/usr/bin/env bash
# Before pushing: lint, then the types (mypy --strict) and whole suite (on real servers) of every service this branch
# changes, and the player's
# unit and browser smoke tests when the player changed. The same choice of what to run as CI's full level
# (.github/workflows/ci.yml). Run by the git pre-push hook and by `make test-changed`; needs no make.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

base=${BASE:-origin/main}
files=$( (git diff --name-only "$base...HEAD"; git diff --name-only HEAD) | sort -u)
if [ -z "$files" ]; then
  echo "test-changed: nothing differs from $base"
  exit 0
fi
everything=
if echo "$files" | grep -qE '^(shared/|\.github/workflows/ci\.yml$|docker-compose)'; then everything=1; fi
wants() { [ -n "$everything" ] || echo "$files" | grep -q "^$1/"; }

if ! echo "$files" | grep -qvE '^(\.beads/|docs/)|\.md$'; then
  echo "test-changed: only beads and docs changed"
  exit 0
fi

echo "== lint"
uvx ruff@0.12.9 check .
uvx ruff@0.12.9 format --check .

for service in karaoke_app separation_service notes_service; do
  if wants "$service"; then
    echo "== $service"
    (cd "$service" && uv run mypy . && uv run pytest -q)
  fi
done

if wants frontend; then
  echo "== player"
  if command -v node >/dev/null && [ "$(node -p 'process.versions.node.split(".")[0]')" -ge 22 ]; then
    (cd frontend && npm test)
  else
    docker run --rm -v "$PWD/frontend":/app -w /app node:24 npm test
  fi
  docker run --rm -v "$PWD/frontend":/app -w /app mcr.microsoft.com/playwright:v1.49.1-jammy \
    bash -c "npm i --no-save --no-package-lock playwright@1.49.1 >/dev/null 2>&1 && node e2e/smoke.mjs"
fi
echo "test-changed: all passed"
