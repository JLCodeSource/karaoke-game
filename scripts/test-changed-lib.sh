# Functions of scripts/test-changed.sh that tests/test_test_changed_lib.py pins. Sourced; run from inside a git checkout.

# pick_base [full]: the ref a run diffs against. BASE wins. CI's full level (the dev -> main PR) compares against
# main; everything else against dev, so a branch cut from dev (or a push into dev) only runs what it changed.
pick_base() {
  if [ -n "${BASE:-}" ]; then echo "$BASE"; return; fi
  if [ "${1:-}" != full ] && git rev-parse --verify -q refs/remotes/origin/dev >/dev/null; then
    echo origin/dev
  else
    echo origin/main
  fi
}

# run_name: a compose project name unique to this worktree and this run, so two runs never share containers or volumes.
run_name() {
  local where
  where=$(git rev-parse --show-toplevel | cksum | cut -d' ' -f1)
  echo "karaoke-ci-$where-$$-$RANDOM"
}

# A passed run is recorded per worktree against the commit and level, so scripts/push.sh can run the checks before the
# connection opens and the pre-push hook (which git runs with the connection already open) finds them done.
tree_clean() { [ -z "$(git status --porcelain)" ]; }
pass_stamp() { git rev-parse --git-path test-changed-pass; }
record_pass() {
  ! tree_clean || echo "$(git rev-parse HEAD) $1" >"$(pass_stamp)"
}
passed_before() {
  tree_clean && [ -f "$(pass_stamp)" ] && grep -qxF "$(git rev-parse HEAD) $1" "$(pass_stamp)"
}

# node_docker IMAGE DIR COMMAND...: run COMMAND in IMAGE with DIR mounted at its own path (so the paths in c8's report are the
# ones the gate looks for) and as the working directory. The container runs as the caller's UID and GID, so what it leaves in
# DIR (node_modules, coverage) is the caller's to delete: a root-owned file would make `git worktree remove` fail. HOME is a
# fresh folder under /tmp (the one place an arbitrary UID can write) for npm's cache: a shared /tmp/.npm made runs at once
# race on it, and npm then died with -errno (exit 243) and, under --silent, no message.
node_docker() {
  local image=$1 dir=$2 home status=0
  shift 2
  home=$(mktemp -d /tmp/karaoke-npm-home.XXXXXX)
  docker run --rm --user "$(id -u):$(id -g)" -e "HOME=$home" -v "$home:$home" -v "$dir:$dir" -w "$dir" "$image" "$@" || status=$?
  rm -rf "$home"
  return "$status"
}

# on_error STATUS COMMAND LINE: the ERR trap's report. set -e alone ends a run with the failing tool's exit code and nothing else
# when the tool is silent (npm ci --silent), so name the section and command.
on_error() {
  echo "test-changed: FAILED (exit $1) in section '${current:-start}': $2 (line $3)" >&2
}
