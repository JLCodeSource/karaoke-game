#!/bin/sh
# Run the benchmark in a Node container (the host has no Node). Mounts the whole repo read-only.
cd "$(dirname "$0")/../.." && docker run --rm -v "$PWD":/repo:ro -w /repo/prototypes/wasm-pitch node:22-slim node bench.mjs
