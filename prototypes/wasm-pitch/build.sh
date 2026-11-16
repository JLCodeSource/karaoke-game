#!/bin/sh
# Build dist/pitch_scalar.wasm and dist/pitch_simd.wasm inside a Rust container (no host toolchain needed).
set -eu
cd "$(dirname "$0")"
mkdir -p dist
docker run --rm -v "$PWD":/w -w /w -v karaoke-cargo-registry:/usr/local/cargo/registry rust:1-slim sh -c '
  set -e
  rustup target add wasm32-unknown-unknown >/dev/null 2>&1
  cargo build --locked --release --target wasm32-unknown-unknown
  cp target/wasm32-unknown-unknown/release/pitch_wasm.wasm dist/pitch_scalar.wasm
  RUSTFLAGS="-C target-feature=+simd128" cargo build --locked --release --target wasm32-unknown-unknown --target-dir target-simd
  cp target-simd/wasm32-unknown-unknown/release/pitch_wasm.wasm dist/pitch_simd.wasm
  chown -R '"$(id -u):$(id -g)"' target target-simd dist Cargo.lock
'
ls -l dist
