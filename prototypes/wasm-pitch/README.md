# Spike: real-time pitch detection in the browser (Rust WebAssembly, AudioWorklet, SwiftF0)

Bead `karaoke-8m1`. Question: does a Rust WebAssembly detector beat the JS YIN in `frontend/js/pitch.js` in accuracy
or CPU, and is it worth a Rust toolchain in the player? All accuracy numbers use a **synthetic** sung melody
(`melody.mjs`: portamento, vibrato, attack and release, formant-like spectrum, breath noise, consonant bursts, room
noise, E2 to A5). There was no real singing to test on, so treat the conclusions as provisional.

## What is here

| File | Purpose |
|---|---|
| `src/lib.rs`, `Cargo.toml` | YIN (same steps as the JS) and McLeod MPM as plain WebAssembly: no wasm-bindgen, a static input buffer in linear memory, scalar and SIMD128 builds (about 20 KB each) |
| `build.sh`, `bench.sh` | Build in a `rust:1-slim` container, run a script in a `node:22-slim` container (the host needs neither) |
| `bench.mjs` | JS against wasm: accuracy on steady tones, time per frame, the current worklet's capture path |
| `melody.mjs`, `experiments.mjs` | The synthetic melody and the sweeps (window, downsampling, thresholds, smoothing) |
| `test.mjs` | 11 tests: wasm against the JS detector, silence and noise, bad arguments (run by CI) |
| `web/pitch-worklet.js`, `web/run.js` | An AudioWorklet that detects pitch itself (ring buffer, optional decimation, JS or wasm) and a page that renders the melody through each configuration |
| `web/swiftf0.js`, `swiftf0_lookahead.py`, `swiftf0.sh` | SwiftF0 live: ONNX Runtime Web in the browser and the same experiment in Python |
| (no CI workflow) | Removed in 0.2.0: the app runs the TypeScript port in `frontend/services/pitch-worklet.ts`, so this spike is kept as the reference it cites |

## Findings

**1. It works in a real AudioWorklet.** Chrome 156 (the app's browser pane): the worklet instantiates the module
synchronously from bytes passed in `processorOptions`, with no glue code and no TextDecoder polyfill. Accuracy in the
browser matches the Node runs. Not tested: Firefox (the article says module imports in worklets fail there; the wasm
modes need no import, the JS mode imports `pitch.js`) and a live microphone.

**2. Where the CPU goes.** Rendering 30 s of the melody (Chrome, offline context, one core):

| Configuration | Render time | Share of one core | Main-thread work |
|---|---|---|---|
| Current: capture worklet, JS YIN on the main thread | 791 ms | 2.6% | 776 ms |
| Worklet + JS YIN, 48 kHz | 830 ms | 2.8% | none |
| Worklet + JS YIN, 12 kHz | 116 ms | 0.4% | none |
| Worklet + wasm YIN scalar, 48 kHz | 488 ms | 1.6% | none |
| Worklet + wasm YIN SIMD, 48 kHz | 143 ms | 0.5% | none |
| Worklet + wasm YIN SIMD, 12 kHz | 62 ms | 0.2% | none |
| Worklet + wasm MPM SIMD, 12 kHz | 63 ms | 0.2% | none |

Downsampling matters as much as WebAssembly: detecting at 12 kHz in plain JS (0.4%) is within a factor of two of wasm
SIMD at 48 kHz (0.5%). The worklet's per-sample window shift costs 0.27% of a core against 0.01% for a ring buffer.

**3. Accuracy (Node, 90 s of melody, window 2048 and hop 1024 unless stated).**
* MPM beats YIN here: 96.0% of voiced frames within 50 cents against 93.8%, fewer misses, median error 0.7 against 1.8
  cents; the cost is more detections in unvoiced stretches, so it needs a voicing gate.
* No octave errors for either on this signal, so it cannot show what median smoothing is for.
* Window: 1536 samples (32 ms) is as accurate as 2048 (MPM 97.4% against 96.0%) and saves 11 ms; 1024 samples loses the
  notes below 110 Hz (about 40% right), as two periods of 82 Hz need 1170 samples.
* Downsampling to 16 kHz or 12 kHz loses nothing (YIN 93.5% and 93.8%, MPM 95.9% and 96.0%) and cuts the cost by 9x
  to 16x.
* The current median-of-3 smoothing hurts YIN at hop 512 (right 93.7% to 92.5%, median error 1.9 to 4.4 cents); it is
  there for octave jumps, which this signal does not produce.
* Thresholds: raising the YIN threshold from 0.15 to 0.3 raises recall (93.8% to 95.1%) and wrong notes (0.7% to
  1.7%); MPM `k` makes no difference and its clarity floor trades misses against false positives.

**4. SwiftF0 live is feasible but poor value on this evidence.** The model takes raw 16 kHz audio and returns a pitch
per 16 ms frame; its documentation says a frame is final after 10 later frames (160 ms). Measured: one frame of
lookahead (16 ms) gives the same accuracy as the full context, and zero lookahead fails (the last frame is degenerate).
In ONNX Runtime Web (WASM, one thread) a run takes 3.7 to 4.0 ms (p95 under 5 ms); running one every 4 frames costs
about 6% of a core, against 0.2% for wasm MPM at 12 kHz, and needs the runtime (several MB) and the 135 KB model.
Accuracy on the synthetic melody: 96.2% right, 3.6% wrong, median 3.8 cents, no better than MPM (95.6%, 1.4%, 0.7
cents). It was trained on real voices, so this data may undersell it; only a real vocal could show whether it beats
MPM on breathy or noisy singing. WebGPU was not tried: the model is too small to need it.

**5. Tooling.**
* Builds are reproducible: two clean rebuilds gave identical SHA-256 hashes (scalar `682806fe...`, SIMD
  `79e95bdd...`). `--locked` keeps the dependency set fixed; the crate has no dependencies.
* The app sets no Content-Security-Policy; adding one would need `wasm-unsafe-eval`. The module is loaded from bytes,
  so the server's `.wasm` MIME type does not matter.
* Committing a 21 KB binary is cheaper than a Rust toolchain for frontend contributors; if this ships, commit it with
  its checksum and have CI rebuild and compare.

### Is a low detection rate safe? (stress test)

`stress.mjs` degrades the 48 kHz signal the way a real microphone path might, then decimates it as the worklet does
and scores both detectors at 48, 24, 16, 12 and 8 kHz (window 42.7 ms at every rate). Still synthetic, but harsher than the clean melody.

- **Rate does not matter for accuracy.** In every condition (clean, high voice 440-784 Hz, low voice 82-165 Hz, low voice
  high-passed at 300 Hz so the fundamental is weak, hard clipping, quiet input) 16 and 12 kHz are within about 0.5 points of 48 kHz.
- **Noise favours downsampling.** With white noise at 3 dB SNR, JS YIN at 48 kHz finds 0.4% of the notes, at 12 kHz 86%; MPM goes
  from 83% to 95%. The decimation low-pass throws away most of the noise bandwidth. (White noise only; real noise is coloured.)
- **Resolution cost is real but small.** Steady tones: median error at 500-880 Hz grows from 0.03 cents (48 kHz, MPM) to 0.6
  (16 kHz) and 1.5 (12 kHz); worst case 2.5 and 4.6 cents against a 50 cent pass mark. At 8 kHz MPM lost one 880 Hz tone entirely.
  Floor of 12 kHz; 16 kHz is the conservative choice.
- **False positives rise as the rate falls** (MPM on unvoiced frames: 36% at 48 kHz, 42% at 12 kHz, 44% at 8 kHz), so a voicing
  gate is needed either way, as noted above.
- **Not a rate problem, but found here:** 50/150 Hz mains hum at 0.15 amplitude drops JS YIN to 35% at every rate (MPM 78%).
  A high-pass at about 70 Hz before detection would likely fix it; not tried yet.

## Recommendation

1. Do the plain-JS version first: detection inside the AudioWorklet, a ring buffer, decimation to 12 kHz, and a 1536
   window. It removes all DSP from the main thread and takes the cost from 2.6% to about 0.4% of a core with no new
   toolchain.
2. Keep the wasm crate as an option, not a dependency: it halves that again, and it is worth having only if a heavier
   detector or a shorter hop needs the headroom.
3. Prefer MPM over YIN, with a voicing gate, after checking on real singing. Revisit SwiftF0 live only if real voices
   show failures that MPM does not fix.
4. Everything above rests on synthetic audio; a real recording of a singer is the missing test.

## Running it

```
./build.sh                     # dist/pitch_scalar.wasm, dist/pitch_simd.wasm
./bench.sh bench.mjs           # JS against wasm, capture path
./bench.sh experiments.mjs     # window, downsampling, thresholds, smoothing
./bench.sh stress.mjs          # noise, hum, clipping, weak fundamental, range, against detection rate
./bench.sh test.mjs            # the tests
./swiftf0.sh path/to/model.onnx   # SwiftF0 lookahead; the model is in the swift-f0 wheel (MIT), not committed
```

The browser pages need a static server at the repo root (`python3 -m http.server`) and open
`prototypes/wasm-pitch/web/index.html` (worklet comparison; needs `dist/*.wasm`) or `web/swiftf0.html` (needs
`dist/swiftf0.onnx` and loads onnxruntime-web 1.22.0 from jsDelivr).
