#!/usr/bin/env bash
# git push that survives a long pre-push run: the checks run first, before any connection to GitHub is open, then the
# push (whose pre-push hook finds this tree already recorded as passed). A tree that passed a full check before (the
# worker's TEST_EVERYTHING run) runs nothing here and prints that pass (docs/testing.md). The SSH keepalive covers the push.
#   scripts/push.sh -u origin my-branch        (arguments are git push's)
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
scripts/test-changed.sh
GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh} -o ServerAliveInterval=30 -o ServerAliveCountMax=40" exec git push "$@"
