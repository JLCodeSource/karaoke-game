#!/usr/bin/env bash
# Before pushing: lint, then the types (mypy --strict) and whole suite (on real servers) of every service this branch
# changes, and the player's unit and browser smoke tests when the player changed. The same choice of what to run as
# CI's full level (.github/workflows/ci.yml). Run by the git pre-push hook and by `make test-changed`; needs no make.
#
# karaoke_app's tests start their own servers (karaoke_app/tests/services.py). The notes and separation suites read
# MINIO_* and REDPANDA_BROKERS: this script points them at TEST_MINIO_* / TEST_REDPANDA_BROKERS when set (as in CI),
# else starts a throwaway MinIO and Redpanda (label karaoke-test) and removes them when it ends.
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

MINIO_IMAGE=pgsty/silo@sha256:c20d112390b9a9ce8c11b8af95ad35bcaa62f4759663c09c936cd8d2b511f329
REDPANDA_IMAGE=docker.redpanda.com/redpandadata/redpanda:v25.3.18
started=()
cleanup() { [ ${#started[@]} -eq 0 ] || docker rm -f "${started[@]}" >/dev/null 2>&1 || true; }
trap cleanup EXIT

wait_for() {  # wait_for WHAT COMMAND...: up to 90 s
  for _ in $(seq 1 90); do
    if "${@:2}" >/dev/null 2>&1; then return 0; fi
    sleep 1
  done
  echo "test-changed: $1 did not start" >&2
  return 1
}

free_port() { python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'; }

servers_for_services() {  # MinIO and Redpanda for the notes and separation suites, once
  [ -z "${MINIO_ENDPOINT_FOR_TESTS:-}" ] || return 0
  if [ -n "${TEST_MINIO_ENDPOINT:-}" ] && [ -n "${TEST_REDPANDA_BROKERS:-}" ]; then
    MINIO_ENDPOINT_FOR_TESTS=$TEST_MINIO_ENDPOINT
    MINIO_KEY_FOR_TESTS=$TEST_MINIO_ACCESS_KEY
    MINIO_SECRET_FOR_TESTS=$TEST_MINIO_SECRET_KEY
    BROKERS_FOR_TESTS=$TEST_REDPANDA_BROKERS
    return 0
  fi
  local tag minio_port kafka_port
  tag=$(date +%s)-$$
  minio_port=$(free_port)
  kafka_port=$(free_port)
  MINIO_KEY_FOR_TESTS=test-user
  MINIO_SECRET_FOR_TESTS=test-password-$tag
  docker run -d --rm --label karaoke-test --name "karaoke-test-minio-$tag" -p "127.0.0.1:$minio_port:9000" \
    -e MINIO_ROOT_USER="$MINIO_KEY_FOR_TESTS" -e MINIO_ROOT_PASSWORD="$MINIO_SECRET_FOR_TESTS" \
    "$MINIO_IMAGE" server /data >/dev/null
  started+=("karaoke-test-minio-$tag")
  docker run -d --rm --label karaoke-test --name "karaoke-test-redpanda-$tag" -p "127.0.0.1:$kafka_port:$kafka_port" \
    "$REDPANDA_IMAGE" redpanda start --mode dev-container --smp 1 \
    --kafka-addr "0.0.0.0:$kafka_port" --advertise-kafka-addr "127.0.0.1:$kafka_port" >/dev/null
  started+=("karaoke-test-redpanda-$tag")
  wait_for MinIO curl -sf "http://127.0.0.1:$minio_port/minio/health/live"
  wait_for Redpanda sh -c "docker exec karaoke-test-redpanda-$tag rpk cluster health | grep -q 'Healthy:.*true'"
  MINIO_ENDPOINT_FOR_TESTS=127.0.0.1:$minio_port
  BROKERS_FOR_TESTS=127.0.0.1:$kafka_port
}

for service in karaoke_app separation_service notes_service; do
  if wants "$service"; then
    echo "== $service"
    (cd "$service" && uv run mypy .)
    if [ "$service" = karaoke_app ]; then
      (cd "$service" && uv run pytest -q)
    else
      servers_for_services
      (cd "$service" && MINIO_ENDPOINT=$MINIO_ENDPOINT_FOR_TESTS MINIO_ACCESS_KEY=$MINIO_KEY_FOR_TESTS \
        MINIO_SECRET_KEY=$MINIO_SECRET_FOR_TESTS MINIO_BUCKET=test-bucket REDPANDA_BROKERS=$BROKERS_FOR_TESTS \
        FORCE_CPU_MODE=1 timeout 1500 flock /tmp/karaoke-gpu.lock uv run pytest -q -m "not api and not slow")
    fi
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
