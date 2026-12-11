#!/usr/bin/env bash
# What a branch's changes need, on real servers: lint; then the types (mypy --strict) and whole suite of every service
# it changes; the player's unit tests when the player changed; the root tests (tests/ and scripts/).
#
#   scripts/test-changed.sh                  before every push (the pre-push hook; `make test-changed`)
#   scripts/test-changed.sh --images --e2e   CI's full level (.github/workflows/ci.yml), in one job:
#        --images  also build the images of the services that changed (their Dockerfiles must still work)
#        --e2e     also run the whole pipeline on the compose stack when the pipeline changed (images built there)
#
# One MinIO and one Redpanda serve every suite: the TEST_MINIO_* / TEST_REDPANDA_BROKERS servers when set, else a
# throwaway pair (label karaoke-test) removed when the script ends. karaoke_app's tests start their own Postgres
# (shared/testing/servers.py). Each section prints how long it took.
#
# Every suite that runs is measured for line and branch coverage (the services with pytest-cov, the player with c8, which
# counts modules no test loads as 0%; the root tests measure scripts/). At the end scripts/coverage_gate.py prints one line per area and fails when an
# area is below coverage-baseline.json. docs/testing.md says how to read and raise the baseline (COVERAGE_UPDATE=1).
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
# The pre-push hook is given GIT_DIR and its kin, naming the repo being pushed: what this run starts must find its own
# repo from where it runs (the tests make temp repos).
# shellcheck disable=SC2046  # one variable name per word
unset $(git rev-parse --local-env-vars)
source scripts/test-changed-lib.sh

images='' e2e='' plan=''
for arg in "$@"; do
  case "$arg" in
    --images) images=1 ;;
    --e2e) e2e=1 ;;
    --plan) plan=1 ;;  # print the base, the compose project and the areas that would run, then stop
    *) echo "test-changed: unknown option $arg" >&2; exit 2 ;;
  esac
done

# Benchmarks (@pytest.mark.slow) assert wall-clock time, which a shared machine can't promise: only the release level
# (--images, as CI's full job runs it) takes them in.
not_slow='and not slow'
if [ -n "$images" ]; then not_slow=''; fi
level=quick
if [ -n "$images$e2e" ]; then level=full; fi
# A tree that already passed in a mode covering this one is not run again (test-changed-lib.sh): the pre-push hook after
# scripts/push.sh's own run, a push after the worker's full check, a review of a merge that changed no file. TEST_RERUN=1 runs it.
mode=$(echo ${TEST_EVERYTHING:+everything} ${images:+images} ${e2e:+e2e})
base=$(pick_base "$level")
if [ -z "${TEST_EVERYTHING:-}" ]; then mode="$mode base:$(git rev-parse -q --verify "$base^{commit}" || echo none)"; fi
mode=${mode# }
started_on=$(head_tree)
if [ -z "$plan" ] && [ -z "${TEST_RERUN:-}" ] && recorded=$(passed_before "$mode"); then
  echo "test-changed: tree $started_on already passed ($recorded); nothing to run for $mode (TEST_RERUN=1 runs it again)"
  exit 0
fi
files=$( (git diff --name-only "$base...HEAD"; git diff --name-only HEAD) | sort -u)
real_files=$files  # the container rule below needs the real paths, even when everything is tested
if [ -n "${TEST_EVERYTHING:-}" ]; then files=everything; fi  # a run by hand: test it all
if [ -z "$files" ]; then
  echo "test-changed: nothing differs from $base"
  exit 0
fi
everything=${TEST_EVERYTHING:-}
if echo "$files" | grep -qE '^(shared/|\.github/workflows/ci\.yml$|scripts/(test-changed\.sh|test-changed-lib\.sh|push\.sh|coverage_gate\.py)$|coverage-baseline\.json$|docker-compose)'; then
  everything=1
fi
wants() { [ -n "$everything" ] || echo "$files" | grep -q "^$1/"; }
# The root tests: tests/ outside its e2e, shared and utils folders (those run in the pipeline and shared sections), and scripts/
root_wanted() { [ -n "$everything" ] || echo "$files" | grep -qE '^(scripts/|tests/[^/]+$)'; }
container=''
if echo "$real_files" | container_changed; then container=1; fi
pipeline_changed() { [ -n "$everything" ] || echo "$files" | grep -qE '^(karaoke_app|separation_service|notes_service|tests/e2e)/' || [ -n "$container" ]; }
# A change to the containers runs the pipeline whatever the flags, so it can't be skipped by accident (a read-only container
# once passed every check but the release one). --e2e only adds it for code changes, where CI's full level asks for it.
if [ -n "$container" ]; then e2e=1; fi

if [ -n "$plan" ]; then
  areas=()
  for area in shared karaoke_app separation_service notes_service mcp_service frontend; do wants "$area" && areas+=("$area"); done
  if root_wanted; then areas+=(root); fi
  run=skip
  if [ -n "$e2e" ] && pipeline_changed; then run=run; fi
  echo "base=$base project=$(run_name) areas=${areas[*]:-none} e2e=$run"
  exit 0
fi

if ! echo "$files" | grep -qvE '^(\.beads/|docs/)|\.md$'; then
  echo "test-changed: only beads and docs changed"
  exit 0
fi

section_start=$SECONDS
trap 'on_error "$?" "$BASH_COMMAND" "$LINENO"' ERR
section() {  # section NAME: ends the previous section (printing its time) and starts the next
  if [ -n "${current:-}" ]; then echo "-- $current took $((SECONDS - section_start))s"; fi
  current=$1
  section_start=$SECONDS
  [ -z "$1" ] || echo "== [$(date -u +%H:%M:%S)] $1"
}

# A killed run (kill -9, OOM) never reaches its EXIT trap: remove the test servers it left before starting new ones
reap_test_servers

# Everything this run writes outside the worktree goes in a folder of its own, removed when it ends (the reaper takes a
# killed run's)
run_tmp=$(mktemp -d "${TMPDIR:-/tmp}/karaoke-run.$$.$(pid_namespace | tr -dc 0-9).XXXXXX")
export TMPDIR=$run_tmp
trap 'remove_scratch "$run_tmp"' EXIT

section lint
uvx ruff@0.12.9 check .
uvx ruff@0.12.9 format --check .
section ''

MINIO_IMAGE=pgsty/silo@sha256:c20d112390b9a9ce8c11b8af95ad35bcaa62f4759663c09c936cd8d2b511f329
# v25.3.18, as docker-compose.yml and shared/testing/servers.py
REDPANDA_IMAGE=docker.redpanda.com/redpandadata/redpanda@sha256:f932b4ebedf5711d4c19d3f38c428ee10208a162f232a313aa741e0271212f8a
project=$(run_name)
COMPOSE=(docker compose -p "$project" -f docker-compose.yml -f docker-compose.e2e.yml)
# CI sets KARAOKE_BUILD_CACHE to read (pull requests) or write (pushes to main) the GitHub Actions layer cache
case "${KARAOKE_BUILD_CACHE:-}" in
  read) COMPOSE+=(-f docker-compose.cache.yml) ;;
  write) COMPOSE+=(-f docker-compose.cache.yml -f docker-compose.cache-write.yml) ;;
esac
started=()
covdir=$(mktemp -d)  # each suite's coverage report, read by the gate at the end
section_logs=$run_tmp
stack_env=$run_tmp/stack.env  # what compose needs to take an e2e stack down (stack-sN.env for shard N), written before it comes up
gate_areas=()
# On a failed or killed run, print what the stack was doing before cleanup removes it: CI's "Logs on failure" step comes
# after this script has torn the stack down.
stack_evidence() {
  echo "== [$(date -u +%H:%M:%S)] stack state at the failure ($project)" >&2
  "${COMPOSE[@]}" ps -a >&2 || true
  local service
  for service in $("${COMPOSE[@]}" config --services 2>/dev/null); do
    echo "-- $service (last 300 lines)" >&2
    "${COMPOSE[@]}" logs --no-color --timestamps --tail 300 "$service" >&2 || true
  done
}
trap 'exit 143' TERM INT  # a cancelled job's signal still runs the EXIT trap below
cleanup() {
  local status=$? stack left=''
  stop_sections
  remove_test_servers "${started[@]}" >/dev/null 2>&1 || true
  for stack in "$run_tmp"/stack*.env; do
    [ -f "$stack" ] || continue
    (
      source "$stack"
      project=$E2E_PROJECT
      COMPOSE[3]=$project
      if [ "$status" -ne 0 ]; then stack_evidence; fi
      "${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
      stack_leftovers "$project"
    ) || left=1
  done
  remove_scratch "$run_tmp" || true
  [ -z "$left" ] || exit 1  # the run fails rather than leaving containers or volumes behind
}
trap cleanup EXIT

# make_tls_dir VAR: a throwaway CA and broker certificate in a new folder, named in VAR.
make_tls_dir() {
  local made
  made=$(mktemp -d)  # inside this run's TMPDIR, which goes when the run ends
  ops/redpanda-tls.sh "$made" >/dev/null
  printf -v "$1" '%s' "$made"
}

servers() {  # one MinIO and one Redpanda for every suite (exports TEST_* so karaoke_app's tests use them too)
  [ -z "${servers_ready:-}" ] || return 0
  take_test_slot
  servers_ready=1
  if [ -n "${TEST_MINIO_ENDPOINT:-}" ] && [ -n "${TEST_REDPANDA_BROKERS:-}" ]; then return 0; fi
  local tag minio_port kafka_port registry_port
  tag=$(date +%s)-$$
  minio_port=$(free_port)
  kafka_port=$(free_port)
  registry_port=$(free_port)
  export TEST_MINIO_ACCESS_KEY=test-user TEST_MINIO_SECRET_KEY=test-password-$tag
  export TEST_REDPANDA_SASL_USER=karaoke-test TEST_REDPANDA_SASL_PASSWORD=test-password-$tag
  test_server "karaoke-test-minio-$tag" /data -p "127.0.0.1:$minio_port:9000" \
    -e MINIO_ROOT_USER="$TEST_MINIO_ACCESS_KEY" -e MINIO_ROOT_PASSWORD="$TEST_MINIO_SECRET_KEY" \
    "$MINIO_IMAGE" server /data >/dev/null
  started+=("karaoke-test-minio-$tag")
  # As the game's broker: a SCRAM login, TLS on the Kafka listener and a login on the registry, proxy and admin API. The
  # first user is created at startup from RP_BOOTSTRAP_USER; the options are shared/testing/redpanda_options.py's.
  local tls_dir proxy_port admin_port
  make_tls_dir tls_dir
  proxy_port=$(free_port)
  admin_port=$(free_port)
  mapfile -t broker_args < <(python3 scripts/redpanda_test_args.py "$kafka_port" "$registry_port" "$proxy_port" \
    "$TEST_REDPANDA_SASL_USER" "$TEST_REDPANDA_SASL_PASSWORD")
  mapfile -t container_args < <(python3 scripts/redpanda_test_args.py --container)
  test_server "karaoke-test-redpanda-$tag" /var/lib/redpanda/data -p "127.0.0.1:$kafka_port:$kafka_port" \
    -p "127.0.0.1:$registry_port:$registry_port" -p "127.0.0.1:$proxy_port:$proxy_port" -p "127.0.0.1:$admin_port:9644" \
    -v "$tls_dir:/tls:ro" -e "RP_BOOTSTRAP_USER=$TEST_REDPANDA_SASL_USER:$TEST_REDPANDA_SASL_PASSWORD" "${container_args[@]}" \
    "$REDPANDA_IMAGE" redpanda start --mode dev-container --smp 1 \
    "${broker_args[@]}" >/dev/null
  started+=("karaoke-test-redpanda-$tag")
  wait_for MinIO 90 curl -sf "http://127.0.0.1:$minio_port/minio/health/live"
  wait_for Redpanda 90 sh -c "docker exec karaoke-test-redpanda-$tag rpk cluster health -X admin.tls.enabled=true -X admin.tls.ca=/tls/ca.pem | grep -q 'Healthy:.*true'"
  wait_for "the schema registry" 90 curl -sf --cacert "$tls_dir/ca.pem" -u "$TEST_REDPANDA_SASL_USER:$TEST_REDPANDA_SASL_PASSWORD" \
    "https://127.0.0.1:$registry_port/subjects"
  export TEST_REDPANDA_TLS_CA=$tls_dir/ca.pem TEST_REDPANDA_PROXY_URL=https://127.0.0.1:$proxy_port
  export TEST_REDPANDA_ADMIN_URL=https://127.0.0.1:$admin_port
  export TEST_MINIO_ENDPOINT=127.0.0.1:$minio_port TEST_REDPANDA_BROKERS=127.0.0.1:$kafka_port
  export TEST_SCHEMA_REGISTRY_URL=https://127.0.0.1:$registry_port
}

# measure AREA: the coverage.py data of the commands that follow go to AREA's file. report AREA DIR [ARGS...]: the coverage
# json report of that data, run in DIR with ARGS. gated KIND AREA FILE: AREA is checked by the gate, from FILE.
measure() { export COVERAGE_FILE="$covdir/$1.coverage"; }
report() { (cd "$2" && uv run coverage json -q "${@:3}" -o "$covdir/$1.json"); }
gated() { gate_areas+=("$1=coveragepy:$covdir/$1.json"); }

compose_name() { echo "${1//_/-}"; }  # karaoke_app -> karaoke-app (the compose service)
built=()

mcp_section() {  # the MCP server is a client of the game's HTTP API: its tests run on a fake of it, with no test servers
  (cd mcp_service && uv run mypy .)
  measure mcp_service
  (cd mcp_service && uv run pytest -q -m "not e2e $not_slow" --cov --cov-report=)
  report mcp_service mcp_service
}

player_section() {
  exec {npm_lock}>>"$run_tmp/npm.lock"  # the e2e section's browser tests install into frontend/ too
  flock "$npm_lock"
  if command -v node >/dev/null && [ "$(node -p 'process.versions.node.split(".")[0]')" -ge 24 ]; then
    (cd frontend && npm ci --silent && npm run coverage)
  else
    node_docker node:24 "$PWD/frontend" bash -c "npm ci --silent && npm run coverage"
  fi
}

service_section() {  # service_section SERVICE
  (cd "$1" && uv run mypy .)
  # --cov reads [tool.coverage] in the service's pyproject.toml (line and branch, test code not counted)
  measure "$1"
  if [ "$1" = karaoke_app ]; then
    (cd "$1" && uv run pytest -q -m "not e2e $not_slow" --cov --cov-report=)
  else
    # The suite's MINIO_* and REDPANDA_BROKERS come from the TEST_* servers (shared/testing/servers.py)
    (cd "$1" && CUDA_VISIBLE_DEVICES= FORCE_CPU_MODE=1 timeout 1500 uv run pytest -q -m "not api $not_slow" --cov --cov-report=)
  fi
  report "$1" "$1"
}

# shared/ and utils/ have no service of their own: the tests of that code run from the repo's own environment (pyproject.toml,
# the dev group), under `coverage run` so the modules the test plugin imports early are measured too. --noconftest because
# karaoke_app's conftest builds the game server, and these tests need only the test servers (shared/testing/servers.py).
shared_section() {
  uv run mypy
  measure shared
  uv run coverage run -m pytest -q --noconftest -p shared.testing.servers -m "not e2e $not_slow" tests/shared tests/utils \
    karaoke_app/tests/shared karaoke_app/tests/test_lyric_align.py karaoke_app/tests/test_schema_registry.py
  report shared .
}

# The root tests (tests/test_*.py: the coverage gate, this script's helpers, the batch runner, the commit-message hook, the
# ruff and Caddy config checks) are the tests of scripts/. They run from the repo's own environment, measured for line and
# branch coverage of scripts/ like every other area. tests/e2e needs the compose stack, tests/shared and tests/utils run above.
root_section() {
  measure root
  uv run coverage run --source=scripts -m pytest -q tests --ignore=tests/e2e --ignore=tests/shared --ignore=tests/utils
  report root . --include='scripts/*'
}

# The compose stack needs these; the values only live as long as the run.
e2e_environment() {
  # Each stack's separator takes this many of the cores, so that stacks at once share the machine
  local share=$(($(nproc) / $(default_slots)))
  export E2E_SEPARATOR_CPUS=$((share < 1 ? 1 : share))
  export MINIO_ROOT_USER=e2e MINIO_ROOT_PASSWORD=e2e-password-not-a-secret MINIO_ACCESS_KEY=e2e
  export MINIO_SECRET_KEY=e2e-password-not-a-secret MINIO_ENDPOINT=minio:9000 MINIO_BUCKET=e2e
  export REDPANDA_BROKERS=redpanda:9092 KARAOKE_API_KEY=e2e-api-key KARAOKE_MCP_TOKEN=e2e-mcp-token
  export REDPANDA_SASL_USER=e2e REDPANDA_SASL_PASSWORD=e2e-redpanda-password-not-a-secret
  export POSTGRES_PASSWORD=e2e-postgres-password-not-a-secret
  export SIGN_UP=open # the specs sign new players up and use them at once
}

# The Python pipeline tests take about this long on the first shard's stack before its browser tests start
PIPELINE_SECONDS=240

# e2e_stack_up NAME ENV_FILE: bring up the compose project NAME for the e2e tests and wait until it answers. What the
# clean-up needs to take it down goes to ENV_FILE first. The stack publishes host ports (8000, 9000, ...) that the live
# stack may hold, so it publishes free ones instead (docker-compose.yml reads HOST_PORT_*). Stacks at once each have
# their own project, ports and folders.
e2e_stack_up() {
  project=$1
  COMPOSE[3]=$project  # docker compose -p PROJECT ...
  e2e_environment
  e2e_ports
  # The broker's Kafka listener is TLS: a throwaway CA and certificate for this stack, in a folder only it mounts (compose
  # stops rather than creating one). The tests and the readiness probe trust the CA through REDPANDA_TLS_CA.
  make_tls_dir e2e_tls
  export REDPANDA_TLS_DIR=$e2e_tls E2E_PROJECT=$project
  # Caddy and the MCP server too (tests/e2e/test_mcp_http.py). Exported, so the clean-up's `down -v` takes them as well
  export COMPOSE_PROFILES=https,mcp
  export -p >"$2"
  timeout 2400 "${COMPOSE[@]}" up -d --build redpanda minio separation-service notes-service karaoke-app caddy mcp-service
  redpanda_healthy() { "${COMPOSE[@]}" exec -T redpanda rpk cluster health -X admin.tls.enabled=true -X admin.tls.ca=/tls/ca.pem | grep -q 'Healthy:.*true'; }
  # The API's /health says nothing about the broker, and Docker accepts on the published Kafka port before Redpanda
  # listens (or when it died at startup): pytest bootstraps from that port, so wait for it. A stack that never gets
  # there prints what it was doing, as the failure is usually in Redpanda's own log.
  {
    wait_for Redpanda 120 redpanda_healthy &&
      wait_for "the Kafka listener on $E2E_BROKER" 60 env REDPANDA_TLS_CA="$e2e_tls/ca.pem" python3 scripts/kafka_ready.py "$E2E_BROKER" &&
      wait_for "the API (karaoke-app)" 120 curl -sf "$E2E_API_URL/health" &&
      wait_for "MinIO" 60 curl -sf "http://$E2E_MINIO_ENDPOINT/minio/health/live" &&
      wait_for "Caddy on port $HTTPS_PORT" 60 curl -sk -o /dev/null "https://localhost:$HTTPS_PORT/"
  } || {
    "${COMPOSE[@]}" ps -a >&2 || true
    "${COMPOSE[@]}" logs --tail 40 redpanda >&2 || true
    exit 1
  }
}

# e2e_browsers SHARD SPECS: the browser tests SPECS against the stack this shell brought up.
e2e_browsers() {
  eval "$(python3 scripts/e2e_host.py "$E2E_API_URL" -- "${COMPOSE[@]}")"  # the host the night's tests sign in as
  # shellcheck disable=SC2086 # one argument per spec
  E2E_SHARD=$1 E2E_ONLY=tests E2E_NETWORK="${project}_default" browser_e2e "$PWD/frontend" $2
}

# finish_shards PID...: wait for the shards from the second on, print each one's log, and fail if any of them failed.
finish_shards() {
  local pid n=1 failed=''
  for pid in "$@"; do
    n=$((n + 1))
    wait "$pid" || failed=1
    echo "== [$(date -u +%H:%M:%S)] e2e browsers, shard $n"
    cat "$run_tmp/shard-$n.log"
  done
  [ -z "$failed" ]
}

e2e_section() {
  local specs shards=() n
  e2e_stack_up "$project" "$stack_env"
  take_shard_slots  # by the load now that the first stack is up; held until this section's shell ends
  specs=$(python3 scripts/e2e_shards.py "$e2e_shards" "$PIPELINE_SECONDS")
  mapfile -t specs <<<"$specs"
  exec {npm_lock}>>"$run_tmp/npm.lock"
  flock "$npm_lock"
  E2E_ONLY=install browser_e2e "$PWD/frontend"  # once: the shards share frontend/node_modules
  # The other shards, once the first stack is up so that their images come from the build cache
  for ((n = 2; n <= ${#specs[@]}; n++)); do
    (
      e2e_stack_up "$project-s$n" "$run_tmp/stack-s$n.env"
      e2e_browsers "$n" "${specs[n - 1]}"
    ) >"$run_tmp/shard-$n.log" 2>&1 &
    shards+=("$!")
  done
  local failed=''
  (
    set -e
    REDPANDA_TLS_CA="$e2e_tls/ca.pem" CUDA_VISIBLE_DEVICES= FORCE_CPU_MODE=1 timeout 1200 \
      uv run --no-project --with pytest --with httpx --with kafka-python --with minio --with numpy \
      pytest -m e2e tests/e2e -ra -p no:cacheprovider
    echo "== [$(date -u +%H:%M:%S)] e2e browsers (frontend/e2e/specs)"
    e2e_browsers 1 "${specs[0]}"
    echo "== [$(date -u +%H:%M:%S)] e2e browsers, sign-up approval"
    SIGN_UP=approval "${COMPOSE[@]}" up -d karaoke-app
    wait_for "the API (karaoke-app, approval mode)" 120 curl -sf "$E2E_API_URL/health"
    "${COMPOSE[@]}" exec -T karaoke-app /app/.venv/bin/python -m host_cli promote-admin "$E2E_HOST_NAME"
    E2E_SIGN_UP=approval E2E_SHARD=approval E2E_ONLY=tests E2E_NETWORK="${project}_default" browser_e2e "$PWD/frontend" approval.spec.mjs
  ) &
  wait "$!" || failed=1
  finish_shards "${shards[@]}" || failed=1
  [ -z "$failed" ]
}

# Everything but the coverage gate runs side by side (KARAOKE_TEST_JOBS at once). The sections that start no test servers or
# compose stacks go first, so they run while another run holds every test slot.
if wants mcp_service; then
  start_section mcp_service mcp_section
  gated mcp_service
  built+=("$(compose_name mcp_service)")
fi
if wants frontend; then
  start_section player player_section
  gate_areas+=("player=c8:$PWD/frontend/coverage/coverage-summary.json")
fi
services=()
for service in karaoke_app separation_service notes_service; do
  wants "$service" && services+=("$service")
done
shared_wanted=''
if wants shared || wants utils || echo "$files" | grep -qE '^(tests/(shared|utils)|karaoke_app/tests/shared)/'; then shared_wanted=1; fi
if [ ${#services[@]} -gt 0 ] || [ -n "$shared_wanted" ]; then
  servers  # waits for a test slot, then starts the MinIO and Redpanda every suite shares
fi
if [ -n "$e2e" ] && pipeline_changed; then
  take_test_slot
  start_section "e2e pipeline (builds the images)" e2e_section
fi
for service in "${services[@]}"; do
  start_section "$service" service_section "$service"
  gated "$service"
  built+=("$(compose_name "$service")")
done
if [ -n "$shared_wanted" ]; then
  start_section "shared and utils" shared_section
  gated shared
fi
if root_wanted; then
  take_test_slot  # tests/test_compose_*, tests/test_two_stacks.py and others start containers
  start_section "root tests (scripts/)" root_section
  gated root
fi
finish_sections

if [ -n "$images" ] && ! { [ -n "$e2e" ] && pipeline_changed; } && [ ${#built[@]} -gt 0 ]; then
  section "images: ${built[*]}"
  e2e_environment
  "${COMPOSE[@]}" build "${built[@]}"
fi

if [ ${#gate_areas[@]} -gt 0 ]; then
  section coverage
  # The batch runner (scripts/batch_runner.py) is held to the 95-100% the services are, line and branch
  if root_wanted; then
    uv run --with pytest-cov pytest -q tests/test_batch_*.py --cov=scripts.batch_runner --cov-branch --cov-fail-under=95
  fi
  # Line and branch per area against coverage-baseline.json.
  # COVERAGE_UPDATE=1 raises the baseline to what this run measured (it never lowers it)
  python3 scripts/coverage_gate.py ${COVERAGE_UPDATE:+--update} --expect-ts frontend/js --expect-ts frontend/services \
    "${gate_areas[@]}"
fi
section ""
record_pass "$mode" "$started_on"
echo "test-changed: all passed"
