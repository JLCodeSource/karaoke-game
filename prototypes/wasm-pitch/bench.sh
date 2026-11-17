#!/bin/sh
# Run a benchmark script in a Node container (the host has no Node), default bench.mjs.
cd "$(dirname "$0")/../.." && docker run --rm -v "$PWD":/repo:ro -w /repo/prototypes/wasm-pitch node:22-slim node "${1:-bench.mjs}"
