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

# A passed run is recorded against the git tree it ran on and its mode, under the clone's common git dir
# (karaoke-fullcheck/<tree>), so every worktree sees it and a merge commit that changes no file is covered too. A mode lists
# what the run did beyond the quick checks, from: everything (TEST_EVERYTHING), images, e2e; "quick" when none. A run without
# everything tests only what differs from its base, so its mode also names that base (base:<sha>). A pass covers a mode that
# asks for nothing it did not run; an everything pass covers any base. scripts/push.sh runs the checks before the connection opens, and the pre-push
# hook (which git runs with the connection already open) finds them done; a review of a tree that already passed skips too.
tree_clean() { [ -z "$(git status --porcelain)" ]; }
head_tree() { git rev-parse 'HEAD^{tree}'; }
pass_stamp() { echo "$(git rev-parse --path-format=absolute --git-common-dir)/karaoke-fullcheck/$1"; }
# record_pass MODE TREE: TREE is what HEAD had when the run started; nothing is recorded unless HEAD still has it, clean.
record_pass() {
  local stamp
  if ! tree_clean || [ "$(head_tree)" != "$2" ]; then return 0; fi
  stamp=$(pass_stamp "$2")
  mkdir -p "${stamp%/*}"
  echo "$1 | commit $(git rev-parse HEAD) | $(date -u +%Y-%m-%dT%H:%M:%SZ)" >>"$stamp"
}
# passed_before MODE: succeeds, printing the record, when the clean tree HEAD has passed in a mode that covers MODE.
passed_before() {
  local stamp line ran word covered
  tree_clean || return 1
  stamp=$(pass_stamp "$(head_tree)")
  [ -f "$stamp" ] || return 1
  while IFS= read -r line; do
    ran=" ${line%% | *} " covered=1
    for word in $1; do
      case $word in
        quick) ;;
        base:*) [[ $ran == *" $word "* || $ran == *" everything "* ]] || covered='' ;;
        *) [[ $ran == *" $word "* ]] || covered='' ;;
      esac
    done
    if [ -n "$covered" ]; then
      echo "$line"
      return 0
    fi
  done <"$stamp"
  return 1
}

# remove_scratch DIR: remove a folder a run made with mktemp, known by its name, and nothing else: an empty or wrong
# variable would otherwise take whatever it names with it.
remove_scratch() {
  case "${1##*/}" in
  karaoke-run.?* | karaoke-npm-home.?*) rm -rf -- "$1" ;;
  *)
    echo "test-changed: refusing to remove '$1': not a run's scratch folder" >&2
    return 1
    ;;
  esac
}

# pid_namespace: this shell's pid namespace (pid:[inode]). With $$ it names the run that owns a test server or npm home, as
# shared/testing/reaper.py reads it back.
pid_namespace() { readlink /proc/$$/ns/pid; }

# node_docker IMAGE DIR COMMAND...: run COMMAND in IMAGE with DIR mounted at its own path (so the paths in c8's report are the
# ones the gate looks for) and as the working directory. The container runs as the caller's UID and GID, so what it leaves in
# DIR (node_modules, coverage) is the caller's to delete: a root-owned file would make `git worktree remove` fail. HOME is a
# fresh folder of the caller's under $TMPDIR (default /tmp), mounted at its own path, for npm's cache: a shared /tmp/.npm made
# runs at once race on it, and npm then died with -errno (exit 243) and, under --silent, no message.
# Docker options may come first (node_docker --network host -e NAME IMAGE DIR COMMAND...), each with its value.
node_docker() {
  local options=() image dir home namespace status=0
  while [ "${1:0:1}" = - ]; do options+=("$1" "$2"); shift 2; done
  image=$1 dir=$2
  shift 2
  namespace=$(pid_namespace)
  # Named after the run (the script's pid and pid namespace inode), so the reaper can remove it if the run is killed
  home=$(mktemp -d -t "karaoke-npm-home.$$.${namespace//[^0-9]/}.XXXXXX")
  docker run --rm "${options[@]}" --user "$(id -u):$(id -g)" -e "HOME=$home" -v "$home:$home" -v "$dir:$dir" -w "$dir" "$image" "$@" || status=$?
  remove_scratch "$home"
  return "$status"
}

# on_error STATUS COMMAND LINE: the ERR trap's report. set -e alone ends a run with the failing tool's exit code and nothing else
# when the tool is silent (npm ci --silent), so name the section and command.
on_error() {
  echo "test-changed: FAILED (exit $1) in section '${current:-start}': $2 (line $3)" >&2
}

# e2e_ports: export HOST_PORT_*, HTTPS_PORT and HTTP_PORT (the host ports docker-compose.yml publishes) as free, distinct ports,
# and E2E_* (where tests/e2e looks for the stack) to match. The e2e stack then runs beside the live one, whatever ports that holds.
e2e_ports() {
  local names=(KAFKA SCHEMA PROXY ADMIN CONSOLE MINIO MINIO_CONSOLE SEPARATION NOTES API) ports i
  # Distinct, and below the kernel's ephemeral range so nothing takes them before docker binds them (shared/testing/ports.py)
  mapfile -t ports < <(python3 -m shared.testing.ports "$((${#names[@]} + 2))" --owner $$)  # + Caddy's two
  for i in "${!names[@]}"; do export "HOST_PORT_${names[$i]}=${ports[$i]}"; done
  # Caddy's (the https profile, in front of the MCP server): the last two
  export HTTPS_PORT=${ports[${#names[@]}]} HTTP_PORT=${ports[$((${#names[@]} + 1))]}
  export E2E_MCP_URL="https://localhost:$HTTPS_PORT/mcp"
  export E2E_API_URL="http://localhost:$HOST_PORT_API" E2E_BROKER="localhost:$HOST_PORT_KAFKA"
  export E2E_MINIO_ENDPOINT="localhost:$HOST_PORT_MINIO" E2E_SEPARATION_PORT=$HOST_PORT_SEPARATION E2E_NOTES_PORT=$HOST_PORT_NOTES
}

# container_changed: reads changed file names on stdin; succeeds when any is a container path (compose files, Dockerfiles,
# ops/, .env.example, tests/e2e/), which need the real pipeline run on them.
container_changed() { grep -qE '^(docker-compose[^/]*\.yml|[^/]+/Dockerfile|ops/|\.env\.example$|tests/e2e/)'; }

# test_server NAME DATA_DIR ARGS...: docker run a throwaway test server named NAME, labelled karaoke-test, with ARGS (docker's
# options, then the image and its command). DATA_DIR, the folder the image declares as a VOLUME, is a tmpfs: otherwise it gets
# an anonymous volume that outlives the container. Mode 1777, as Redpanda runs as its own user. The owner labels name this
# shell ($$) and its pid namespace, so the reaper (shared/testing/reaper.py) removes the server if the run dies untidily.
test_server() {
  local name=$1 data=$2
  shift 2
  docker run -d --rm --label karaoke-test --label "karaoke-test.pid=$$" --label "karaoke-test.pidns=$(pid_namespace)" \
    --name "$name" --tmpfs "$data:mode=1777" "$@"
}

# remove_test_servers NAME...: remove the named test servers and their anonymous volumes (-v); nothing to do without names.
remove_test_servers() {
  [ $# -eq 0 ] || docker rm -f -v "$@"
}

# reap_test_servers: remove the test servers a killed run left behind, and their volumes (shared/testing/reaper.py says which).
# Run from the repo root. A failing reaper is reported but does not stop the run.
reap_test_servers() {
  python3 -m shared.testing.reaper || echo "test-changed: the test server reaper failed; carrying on" >&2
}

# browser_e2e FRONTEND_DIR (E2E_SPECS: only those specs; E2E_ONLY=install or tests: only that half): the browser workflow tests (frontend/e2e/specs, Playwright Test) against the stack at E2E_API_URL.
# Playwright Test is PLAYWRIGHT_VERSION, installed for the run only (the hand-run scripts in frontend/e2e use the same).
# It runs in the pinned Playwright image, against E2E_API_URL.
PLAYWRIGHT_VERSION=1.49.1
AXE_VERSION=4.10.1  # @axe-core/playwright, for the accessibility checks in the browser tests
browser_e2e() {
  local dir=$1 version=$PLAYWRIGHT_VERSION run
  shift # the rest, if any, are the specs to run (default: all of them)
  # Each step is bounded and says where it is: a hung install or browser start must fail, not sit silent. The suite's own
  # limits (e2e/playwright.config.mjs: per test, globalTimeout 45 minutes) are inside the 50 minutes given to the run.
  local stamp='echo "[$(date -u +%H:%M:%S)] e2e browsers:' # one line: the tests read the command's last line
  local install="$stamp npm ci\" && timeout 600 npm ci --silent && $stamp installing @playwright/test@$version\" && timeout 300 npm i --no-save --no-package-lock @playwright/test@$version @axe-core/playwright@$AXE_VERSION --loglevel=error"
  local tests="$stamp starting Playwright against \${E2E_API_URL:-?}\" && timeout -k 30 3000 npx playwright test -c e2e/playwright.config.mjs${E2E_SPECS:+ $E2E_SPECS}${*:+ $*}"
  case "${E2E_ONLY:-}" in
    install) run=$install ;;
    tests) run=$tests ;;
    *) run="$install && $tests" ;;
  esac
  # Always in the pinned Playwright image, the path every passing run takes. GitHub's runner has Node 24 and Chrome, and
  # Playwright run there on the host printed nothing for 50 minutes (karaoke-ci-browsers-in-image).
  # In the stack's own network (E2E_NETWORK) when named: on the host network Chrome sees every other run's Docker
  # networks come and go, and fails pages with net::ERR_NETWORK_CHANGED. There, localhost:5000 is forwarded to
  # karaoke-app, so the pages keep localhost's secure origin, which the microphone needs.
  local where=(--network host -e E2E_API_URL)
  if [ -n "${E2E_NETWORK:-}" ]; then
    where=(--network "$E2E_NETWORK" -e E2E_API_URL=http://localhost:5000)
    run="node -e 'require(\"net\").createServer((c) => { const s = require(\"net\").connect(5000, \"karaoke-app\"); s.on(\"error\", () => c.destroy()); c.on(\"error\", () => s.destroy()); c.pipe(s).pipe(c); }).listen(5000)' & $run"
  fi
  node_docker "${where[@]}" -e KARAOKE_API_KEY -e E2E_HOST_NAME -e E2E_HOST_PASSWORD -e E2E_HOST_TOTP -e E2E_SIGN_UP -e E2E_SHARD -e CI "mcr.microsoft.com/playwright:v$version-jammy" "$dir" bash -c "$run"
}

# stack_leftovers PROJECT: fail, naming them, when containers, volumes or networks of compose project PROJECT remain.
stack_leftovers() {
  local label="label=com.docker.compose.project=$1" left
  left=$({
    docker ps -aq --filter "$label" | sed 's/^/container /'
    docker volume ls -q --filter "$label" | sed 's/^/volume /'
    docker network ls -q --filter "$label" | sed 's/^/network /'
  })
  [ -z "$left" ] || { echo "test-changed: compose project $1 left behind:" >&2; echo "$left" >&2; return 1; }
}

# free_port: a free host port for a test server, below the ephemeral range (shared/testing/ports.py). Run from the repo root.
free_port() { python3 -m shared.testing.ports 1 --owner $$; }

# wait_for WHAT SECONDS COMMAND...: run COMMAND once a second until it succeeds, SECONDS times at most.
wait_for() {
  for _ in $(seq 1 "$2"); do
    if "${@:3}" >/dev/null 2>&1; then return 0; fi
    sleep 1
  done
  echo "test-changed: $1 did not become ready" >&2
  return 1
}

# default_slots [CPUS GIB]: the most runs this machine ever takes at once (this one's cores and memory when not given):
# one per 6 cores and per 16 GiB, at least one. How many go at a given moment follows its load (machine_has_room).
default_slots() {
  local cpus=${1:-$(nproc)} gib=${2:-$(awk '/^MemTotal:/ { printf "%.0f", $2 / 1048576 }' /proc/meminfo)} slots
  local least=1
  slots=$((cpus / 6 < gib / 16 ? cpus / 6 : gib / 16))
  echo $((slots < least ? least : slots))
}

# What another run, or another shard, needs to start beside the ones already going: room for the load it will add (its
# stack's separator and browser, RUN_LOAD) under MOST_LOAD_PER_CORE of the 1-minute load average (two runs passed at about
# 1.25 per core, four failed browser tests at 3.5), this much memory free, and the last admission old enough that its load
# shows in that average.
MOST_LOAD_PER_CORE=1
FREE_GIB_PER_RUN=12
RUN_LOAD=6
SETTLE_SECONDS=60

# machine_has_room [N]: succeeds when the load and free memory leave room for N more runs or shards, 1 when not given
# (KARAOKE_LOADAVG, KARAOKE_MEMINFO and KARAOKE_CORES stand in for this machine's, for tests).
machine_has_room() {
  local load free
  read -r load _ <"${KARAOKE_LOADAVG:-/proc/loadavg}"
  free=$(awk '/^MemAvailable:/ { printf "%d", $2 / 1048576 }' "${KARAOKE_MEMINFO:-/proc/meminfo}")
  [ "$((${load%.*} + RUN_LOAD * ${1:-1}))" -le "$((${KARAOKE_CORES:-$(nproc)} * MOST_LOAD_PER_CORE))" ] &&
    [ "$free" -ge "$((FREE_GIB_PER_RUN * ${1:-1}))" ]
}

# slot_held FILE: succeeds when a run holds the slot whose lock file is FILE, deleted or not
slot_held() {
  { [ -e "$1" ] && ! flock -n "$1" true; } || held_though_deleted "$1"
}

# may_start BASE SLOTS: succeeds when no other run holds a slot (a run alone always starts, however busy the machine),
# or when there is room and none was admitted in the last SETTLE_SECONDS (a held slot's file carries its admission time).
may_start() {
  local slot admitted newest=0 taken=''
  for ((slot = 0; slot < $2; slot++)); do
    if slot_held "$1.$slot"; then
      taken=1
      admitted=$(stat -c %Y "$1.$slot" 2>/dev/null || echo 0)
      newest=$((admitted > newest ? admitted : newest))
    fi
  done
  [ -z "$taken" ] ||
    { machine_has_room && [ $(($(date +%s) - newest)) -ge "${KARAOKE_SETTLE_SECONDS:-$SETTLE_SECONDS}" ]; }
}

# held_though_deleted FILE: succeeds when a process still has FILE open although it was deleted (something cleared /tmp):
# its flock is on the old file, so a new one under that name would hand the same slot out twice.
held_though_deleted() {
  [ -n "$(find /proc/[0-9]*/fd -lname "$1 (deleted)" 2>/dev/null)" ]
}

# claim_slot FILE VAR: succeeds when no run holds the slot of FILE: holds it until this run ends, on a descriptor named
# in VAR, and stamps the admission time.
claim_slot() {
  local fd
  held_though_deleted "$1" && return 1
  exec {fd}>>"$1"
  if flock -n "$fd"; then
    touch "$1"
    printf -v "$2" '%s' "$fd"
    return 0
  fi
  exec {fd}>&-
  return 1
}

# slot_settings: set base, where the slot lock files start, and slots, how many there are
slot_settings() {
  base=${KARAOKE_FULLCHECK_LOCK:-/tmp/karaoke-fullcheck.lock}
  slots=${KARAOKE_TEST_SLOTS:-$(default_slots)}
}

# first_waiting BASE: print the ticket of the run that has waited longest for a slot, removing those of runs that died
# while waiting (nothing holds their lock any more); fail when no run waits. Call it under BASE.admit.
first_waiting() {
  local ticket
  for ticket in "$1".ticket.*; do
    [ -e "$ticket" ] || continue
    if flock -n "$ticket" true; then rm -f "$ticket"; continue; fi
    echo "$ticket"
    return 0
  done
  return 1
}

# take_test_slot: wait for, then hold until the run ends, one of KARAOKE_TEST_SLOTS (default: default_slots) test
# slots, once may_start allows it, so that as many runs start test servers and compose stacks at once as the machine has
# room for and the rest wait, first come first served: each waiting run holds a numbered ticket,
# <KARAOKE_FULLCHECK_LOCK>.ticket.N, and only the oldest may take a slot. Slot N is an flock on <KARAOKE_FULLCHECK_LOCK>.N (default /tmp/karaoke-fullcheck.lock.N);
# runs decide one at a time, under <KARAOKE_FULLCHECK_LOCK>.admit. Only the sections that start servers or stacks take
# one, so lint, types and the player's unit tests never wait.
take_test_slot() {
  local base slots
  slot_settings
  local slot admit said='' mine ticket
  [ -z "${test_slot:-}" ] || return 0
  # Numbered by the time it was taken, so no counter file can be lost
  ticket=$(printf '%s.ticket.%020d' "$base" "$(date +%s%N)")
  exec {mine}>>"$ticket"
  flock "$mine"
  while :; do
    exec {admit}>>"$base.admit"
    flock "$admit"
    if [ ! -e "$ticket" ]; then # deleted while waiting: take its place in the queue again
      exec {mine}>&-
      exec {mine}>>"$ticket"
      flock "$mine"
    fi
    if [ "$(first_waiting "$base")" = "$ticket" ] && may_start "$base" "$slots"; then
      for ((slot = 0; slot < slots; slot++)); do
        if claim_slot "$base.$slot" test_slot; then
          rm -f "$ticket"
          exec {mine}>&- {admit}>&-
          return 0
        fi
      done
    fi
    exec {admit}>&-
    [ -n "$said" ] || echo "test-changed: waiting for room to start: at most $slots runs at once, fewer on a busy machine"
    said=1
    sleep 1
  done
}

# take_shard_slots: set e2e_shards, how many stacks the browser tests run on, once the first is up. Each further shard
# loads the machine as a run does, so it is admitted as one, with a slot of its own held until this shell ends: the first
# as a run would be (may_start), the next with room for it and those before it, MOST_SHARDS in all at most.
# KARAOKE_E2E_SHARDS sets the number instead, whatever the machine does. While a run waits for a slot, none is taken
# here: it comes first.
MOST_SHARDS=3

take_shard_slots() {
  local base slots
  slot_settings
  local slot admit shard_slot
  local by_hand=${KARAOKE_E2E_SHARDS:-}
  e2e_shards=1
  exec {admit}>>"$base.admit"
  flock "$admit"
  if ! first_waiting "$base" >/dev/null && { [ -n "$by_hand" ] || may_start "$base" "$slots"; }; then
    for ((slot = 0; slot < slots && e2e_shards < ${by_hand:-$MOST_SHARDS}; slot++)); do
      [ -n "$by_hand" ] || machine_has_room "$e2e_shards" || break
      if claim_slot "$base.$slot" shard_slot; then e2e_shards=$((e2e_shards + 1)); fi
    done
  fi
  exec {admit}>&-
  e2e_shards=${by_hand:-$e2e_shards}
}

# Sections that don't depend on each other run side by side, KARAOKE_TEST_JOBS at once (default: default_slots). Each one
# writes its own log under $section_logs, printed whole when it ends, so the logs never interleave.
section_pids=() section_names=() section_began=() failed_sections=()

# start_section NAME COMMAND...: run COMMAND as the section NAME, in a shell of its own, once there is room for it.
start_section() {
  local name=$1 limit=${KARAOKE_TEST_JOBS:-$(default_slots)} log
  shift
  while [ "${#section_pids[@]}" -ge "$limit" ]; do reap_section; done
  log="$section_logs/section-${#section_began[@]}.log"
  echo "== [$(date -u +%H:%M:%S)] started: $name"
  (
    set -eE
    current=$name
    trap 'on_error "$?" "$BASH_COMMAND" "$LINENO"' ERR
    "$@"
  ) >"$log" 2>&1 &
  section_pids[${#section_began[@]}]=$!
  section_names[${#section_began[@]}]=$name
  section_began[${#section_began[@]}]=$SECONDS
}

# reap_section: wait for whichever section ends next, print its log under its name, and note it when it failed.
reap_section() {
  local done_pid='' status=0 n
  wait -n -p done_pid "${section_pids[@]}" || status=$?
  for n in "${!section_pids[@]}"; do
    [ "${section_pids[$n]}" = "$done_pid" ] || continue
    echo "== [$(date -u +%H:%M:%S)] ${section_names[$n]}"
    cat "$section_logs/section-$n.log"
    echo "-- ${section_names[$n]} took $((SECONDS - section_began[n]))s"
    [ "$status" -eq 0 ] || failed_sections+=("${section_names[$n]}")
    unset "section_pids[$n]"
  done
}

# finish_sections: wait for every section still running; fail, naming them, when any section failed.
finish_sections() {
  while [ "${#section_pids[@]}" -gt 0 ]; do reap_section; done
  [ "${#failed_sections[@]}" -eq 0 ] || {
    local IFS=,
    echo "test-changed: failed sections: ${failed_sections[*]}" >&2
    return 1
  }
}

# stop_sections: end the sections still running, and all they started, when the run is cut short.
stop_sections() {
  local pid
  for pid in "${section_pids[@]}"; do kill_tree "$pid"; done
  section_pids=()
}
kill_tree() {
  local child
  for child in $(pgrep -P "$1" || true); do kill_tree "$child"; done
  kill "$1" 2>/dev/null || true
}
