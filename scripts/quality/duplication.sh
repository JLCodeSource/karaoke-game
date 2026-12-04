#!/usr/bin/env bash
# Copy-paste report (jscpd) over the Python and TypeScript sources, tests and generated files excluded
# (scripts/quality/jscpd.json). Reports only: it never fails on what it finds. docs/quality/duplication.md reads it.
#
#   scripts/quality/duplication.sh                  every clone of 50 tokens or more, then the totals
#   scripts/quality/duplication.sh --min-tokens 35  any other jscpd option is passed on
#
# Uses the local Node when it is 20 or newer, else the node:24-slim image.
set -euo pipefail
JSCPD=jscpd@5.4.3
cd "$(dirname "$0")/../.."
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
args=(--yes "$JSCPD" --config scripts/quality/jscpd.json --output "$out" "$@" .)
if command -v node >/dev/null && [ "$(node -p 'process.versions.node.split(".")[0]')" -ge 20 ]; then
  npx "${args[@]}"
else
  docker run --rm --user "$(id -u):$(id -g)" -e "HOME=$out" -e NO_UPDATE_NOTIFIER=1 -e npm_config_update_notifier=false \
    -v "$out:$out" -v "$PWD:$PWD" -w "$PWD" node:24-slim npx "${args[@]}"
fi
