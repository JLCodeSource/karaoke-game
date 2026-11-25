#!/usr/bin/env bash
# git push that survives a long pre-push run: the checks run first, before any connection to GitHub is open, then the
# push (whose pre-push hook finds them already recorded for this commit). The SSH keepalive covers the push itself.
#   scripts/push.sh -u origin my-branch        (arguments are git push's)
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
scripts/test-changed.sh
GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh} -o ServerAliveInterval=30 -o ServerAliveCountMax=40" exec git push "$@"
