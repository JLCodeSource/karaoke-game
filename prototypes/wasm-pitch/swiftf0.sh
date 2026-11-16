#!/bin/sh
# SwiftF0 lookahead experiment. Usage: ./swiftf0.sh path/to/swift_f0/model.onnx
# (the model ships in the swift-f0 wheel: `pip download --no-deps swift-f0`, MIT licence; it is not committed here).
set -eu
cd "$(dirname "$0")"
MODEL="$(readlink -f "$1")"
DATA="$(mktemp -d)"
trap 'rm -rf "$DATA"' EXIT
docker run --rm -v "$PWD":/w:ro -v "$DATA":/data -w /w node:22-slim node dump-melody.mjs /data
docker run --rm -v "$PWD":/w:ro -v "$DATA":/data:ro -v "$MODEL":/model.onnx:ro python:3.12-slim \
  sh -c 'pip install -q onnxruntime numpy soxr >/dev/null 2>&1; python /w/swiftf0_lookahead.py /model.onnx /data'
