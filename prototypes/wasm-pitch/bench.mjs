// Benchmark: JS YIN (frontend/js/pitch.js) vs the Rust WebAssembly detectors, plus the cost of the current
// AudioWorklet window shifting. Run with `./bench.sh` (needs dist/*.wasm from `./build.sh`).
import { readFile } from "node:fs/promises";
import { detectPitch } from "../../frontend/js/pitch.js";

const RATE = 48000;
const MIN_HZ = 70, MAX_HZ = 900;

async function load(file) {
  const { instance } = await WebAssembly.instantiate(await readFile(new URL(`./dist/${file}`, import.meta.url)), {});
  const x = instance.exports;
  const frame = new Float32Array(x.memory.buffer, x.frame_ptr(), x.frame_capacity());
  return { x, frame };
}
const scalar = await load("pitch_scalar.wasm");
const simd = await load("pitch_simd.wasm");

function wasmDetector(mod, kind) {
  return (samples) => {
    mod.frame.set(samples);
    const hz = kind === "yin"
      ? mod.x.detect_yin(samples.length, RATE, MIN_HZ, MAX_HZ, 0.15, 0.01)
      : mod.x.detect_mpm(samples.length, RATE, MIN_HZ, MAX_HZ, 0.9, 0.6, 0.01);
    return hz > 0 ? hz : null;
  };
}
const detectors = {
  "js yin": (s) => detectPitch(s, RATE)?.hz ?? null,
  "wasm yin (scalar)": wasmDetector(scalar, "yin"),
  "wasm yin (simd)": wasmDetector(simd, "yin"),
  "wasm mpm (scalar)": wasmDetector(scalar, "mpm"),
  "wasm mpm (simd)": wasmDetector(simd, "mpm"),
};

// ---- synthetic voice-like frames with known pitch ------------------------------------------------------
let seed = 12345;
const rand = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 4294967296);
const gauss = () => Math.sqrt(-2 * Math.log(rand() + 1e-12)) * Math.cos(2 * Math.PI * rand());

function voice(f0, size, { snrDb = Infinity, vibratoCents = 0, weakFundamental = false, harmonics = 8 } = {}) {
  const out = new Float32Array(size);
  const phases = Array.from({ length: harmonics }, () => rand() * 2 * Math.PI);
  let phase = 0;
  const vibHz = 5.5, vibPhase = rand() * 2 * Math.PI;
  for (let i = 0; i < size; i++) {
    const f = f0 * 2 ** ((vibratoCents / 1200) * Math.sin(2 * Math.PI * vibHz * (i / RATE) + vibPhase));
    phase += (2 * Math.PI * f) / RATE;
    let v = 0;
    for (let h = 1; h <= harmonics; h++) {
      let a = 1 / h;
      if (weakFundamental && h === 1) a = 0.25; // the fundamental is quieter than the 2nd and 3rd harmonics
      if (weakFundamental && h === 2) a = 1;
      v += a * Math.sin(h * phase + phases[h - 1]);
    }
    out[i] = v;
  }
  let power = 0;
  for (const v of out) power += v * v;
  const scale = 0.4 / Math.sqrt(power / size);
  const noiseStd = Number.isFinite(snrDb) ? 0.4 / 10 ** (snrDb / 20) : 0;
  for (let i = 0; i < size; i++) out[i] = out[i] * scale + noiseStd * gauss();
  return out;
}

const pitches = Array.from({ length: 36 }, (_, i) => 82.41 * 2 ** (i / 36 * 3.4)); // ~E2 to ~A5
const scenarios = [
  ["clean", {}],
  ["noise 20 dB", { snrDb: 20 }],
  ["noise 10 dB", { snrDb: 10 }],
  ["vibrato +-40 cents", { vibratoCents: 40, snrDb: 20 }],
  ["weak fundamental", { weakFundamental: true, snrDb: 20 }],
];

function evaluate(size) {
  const rows = [];
  for (const [name, det] of Object.entries(detectors)) {
    for (const [scenario, opts] of scenarios) {
      let ok = 0, oct = 0, miss = 0, wrong = 0;
      const errs = [];
      for (const f0 of pitches) {
        for (let rep = 0; rep < 3; rep++) {
          const hz = det(voice(f0, size, opts));
          if (hz === null) { miss++; continue; }
          const cents = 1200 * Math.log2(hz / f0);
          const folded = cents - 1200 * Math.round(cents / 1200);
          if (Math.abs(cents) <= 50) { ok++; errs.push(Math.abs(cents)); }
          else if (Math.abs(folded) <= 50) oct++;
          else wrong++;
        }
      }
      errs.sort((a, b) => a - b);
      const n = pitches.length * 3;
      rows.push({ detector: name, scenario, right: `${((100 * ok) / n).toFixed(0)}%`, octave: `${((100 * oct) / n).toFixed(0)}%`, none: `${((100 * miss) / n).toFixed(0)}%`, wrong: `${((100 * wrong) / n).toFixed(0)}%`, "median cents": errs.length ? errs[errs.length >> 1].toFixed(1) : "-" });
    }
  }
  return rows;
}

function timeIt(fn, iterations) {
  for (let i = 0; i < 200; i++) fn();
  const samples = [];
  for (let round = 0; round < 15; round++) {
    const t0 = performance.now();
    for (let i = 0; i < iterations; i++) fn();
    samples.push(((performance.now() - t0) * 1000) / iterations);
  }
  samples.sort((a, b) => a - b);
  return samples[samples.length >> 1];
}

const hopHz = RATE / 1024; // detections per second at the player's hop of 1024 samples
for (const size of [1024, 2048]) {
  console.log(`\n=== accuracy, frame ${size} samples (${((size / RATE) * 1000).toFixed(1)} ms), ${pitches.length * 3} frames per cell ===`);
  console.table(evaluate(size));
  const frame = voice(220, size, { snrDb: 20 });
  const rows = Object.entries(detectors).map(([name, det]) => {
    const us = timeIt(() => det(frame), 200);
    return { detector: name, "us per frame": us.toFixed(1), [`cpu % at ${hopHz.toFixed(0)} frames/s`]: ((us * hopHz) / 1e4).toFixed(2) };
  });
  console.log(`=== time per frame, ${size} samples, 220 Hz tone (median of 15 rounds) ===`);
  console.table(rows);
}

// ---- the worklet's capture path: sliding window of 2048 samples fed by 128-sample blocks -----------------
const FRAME = 2048, HOP = 1024, BLOCK = 128;
const input = Float32Array.from({ length: BLOCK }, () => rand() - 0.5);
function currentCapture() {
  const frame = new Float32Array(FRAME);
  let filled = 0, valid = 0, posted = 0;
  return () => {
    for (let i = 0; i < BLOCK; i++) {
      frame.copyWithin(0, 1);
      frame[FRAME - 1] = input[i];
      valid = Math.min(valid + 1, FRAME);
      if (++filled >= HOP && valid === FRAME) { filled = 0; posted += frame.slice()[0]; }
    }
    return posted;
  };
}
function ringCapture() {
  const ring = new Float32Array(FRAME);
  const out = new Float32Array(FRAME);
  let head = 0, filled = 0, valid = 0, posted = 0;
  return () => {
    for (let i = 0; i < BLOCK; i++) {
      ring[head] = input[i];
      head = head + 1 === FRAME ? 0 : head + 1;
    }
    valid = Math.min(valid + BLOCK, FRAME);
    filled += BLOCK;
    if (filled >= HOP && valid === FRAME) {
      filled = 0;
      out.set(ring.subarray(head), 0);
      out.set(ring.subarray(0, head), FRAME - head);
      posted += out[0];
    }
    return posted;
  };
}
const blocksPerSecond = RATE / BLOCK;
console.log(`\n=== worklet capture path (${BLOCK}-sample blocks, ${blocksPerSecond.toFixed(0)} blocks/s; budget per block is ${((BLOCK / RATE) * 1e6).toFixed(0)} us) ===`);
console.table(
  [["current: shift window per sample", currentCapture()], ["ring buffer, copy out per hop", ringCapture()]].map(([name, fn]) => {
    const us = timeIt(fn, 500);
    return { approach: name, "us per block": us.toFixed(2), "cpu % of one core": ((us * blocksPerSecond) / 1e4).toFixed(2) };
  }),
);
