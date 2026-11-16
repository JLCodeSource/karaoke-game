# Spike: pitch detection as plain Rust WebAssembly

Question (bead `karaoke-8m1`): does a Rust WebAssembly detector beat the JS YIN in `frontend/js/pitch.js` in accuracy
or CPU, and is it worth a Rust toolchain in the player?

* `src/lib.rs`: YIN (same steps as the JS) and McLeod MPM. No wasm-bindgen: a static input buffer in linear memory
  and `extern "C"` functions, so the worklet writes into a `Float32Array` view and needs no TextDecoder polyfill.
  Inner loops are scalar or WebAssembly SIMD128 (`dist/pitch_scalar.wasm`, `dist/pitch_simd.wasm`, about 20 KB each).
* `build.sh` builds both in a `rust:1-slim` container. `bench.sh` runs `bench.mjs` in a Node container.

## Results (Node 22 / V8, 48 kHz, synthetic voice-like frames with known pitch)

| 2048-sample frame | us per frame | share of one core at 47 frames/s |
|---|---|---|
| JS YIN (current) | 576 | 2.7% |
| WASM YIN, scalar | 276 | 1.3% |
| WASM YIN, SIMD128 | 72 | 0.34% |
| WASM MPM, SIMD128 | 122 | 0.57% |

* Accuracy on the synthetic frames is the same for all of them at 2048 samples (100% within 50 cents, no octave
  errors, including a weak-fundamental case). At 1024 samples YIN and MPM both lose the lowest pitches.
* The worklet's per-sample window shift costs 7.3 us per 128-sample block (0.27% of a core); a ring buffer costs 0.24 us.

## Reading

SIMD WebAssembly is about 8x faster than the JS, but the JS already uses under 3% of a core, so the saving is small in
absolute terms. The detector is not the bottleneck: latency is set by the window (42.7 ms at 2048), and accuracy on a
real voice is not measured here. WASM becomes worthwhile if it allows a heavier detector (a learned model such as
SwiftF0), a shorter hop, or running in the worklet off the main thread. Not tested: a real browser worklet, a real
voice, WebGPU (out of scope).
