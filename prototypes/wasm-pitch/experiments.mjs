// Experiments on window, hop, downsampling, thresholds and post-processing, on the synthetic melody.
// Run with ./bench.sh experiments.mjs
import { readFile } from "node:fs/promises";
import { detectPitch } from "../../frontend/js/pitch.js";
import { createSmoother } from "../../frontend/js/pitch.js";
import { makeMelody, truthAt } from "./melody.mjs";

const RATE = 48000;
async function load(file) {
  const { instance } = await WebAssembly.instantiate(await readFile(new URL(`./dist/${file}`, import.meta.url)), {});
  const x = instance.exports;
  return { x, frame: new Float32Array(x.memory.buffer, x.frame_ptr(), x.frame_capacity()) };
}
const simd = await load("pitch_simd.wasm");
const yinWasm = (opts = {}) => (s, sr) => {
  simd.frame.set(s);
  const hz = simd.x.detect_yin(s.length, sr, 70, 900, opts.threshold ?? 0.15, 0.01);
  return hz > 0 ? hz : null;
};
const mpmWasm = (opts = {}) => (s, sr) => {
  simd.frame.set(s);
  const hz = simd.x.detect_mpm(s.length, sr, 70, 900, opts.k ?? 0.9, opts.clarity ?? 0.6, 0.01);
  return hz > 0 ? hz : null;
};
const yinJs = (s, sr) => detectPitch(s, sr)?.hz ?? null;

const tracks = [1, 2, 3].map((seed) => makeMelody({ seed, seconds: 30 }));
const BINS = [["<110 Hz", 0, 110], ["110-220", 110, 220], ["220-440", 220, 440], [">440", 440, 1e9]];

/** Decimate by `d` with a windowed-sinc low-pass (cutoff 0.45 of the new Nyquist), for the whole signal. */
function decimate(x, d) {
  if (d === 1) return x;
  const taps = 16 * d + 1, fc = 0.45 / d, mid = taps >> 1;
  const h = Float32Array.from({ length: taps }, (_, i) => {
    const k = i - mid;
    const sinc = k === 0 ? 2 * fc : Math.sin(2 * Math.PI * fc * k) / (Math.PI * k);
    return sinc * (0.54 + 0.46 * Math.cos((Math.PI * k) / mid));
  });
  const out = new Float32Array(Math.floor(x.length / d));
  for (let o = 0; o < out.length; o++) {
    let s = 0;
    const base = o * d - mid;
    for (let t = 0; t < taps; t++) {
      const idx = base + t;
      if (idx >= 0 && idx < x.length) s += h[t] * x[idx];
    }
    out[o] = s;
  }
  return out;
}

/** Run a detector over every track; returns per-frame results [{truth, hz}] at the 48 kHz time base. */
function run(detector, { window = 2048, hop = 1024, decim = 1, post = null } = {}) {
  const frames = [];
  for (const t of tracks) {
    const x = decimate(t.signal, decim);
    const rate = RATE / decim, w = Math.round(window / decim), h = Math.round(hop / decim);
    const smooth = post ? post() : null;
    for (let start = 0; start + w <= x.length; start += h) {
      const centre = (start + (w >> 1)) * decim;
      let hz = detector(x.subarray(start, start + w), rate);
      if (smooth) hz = smooth(hz);
      frames.push({ truth: truthAt(t.f0, centre), hz });
    }
  }
  return frames;
}

function score(frames) {
  const c = { right: 0, octave: 0, wrong: 0, miss: 0, voiced: 0, unvoiced: 0, falsePos: 0 };
  const errs = [];
  const byBin = BINS.map(() => ({ right: 0, n: 0 }));
  for (const { truth, hz } of frames) {
    if (truth === 0) {
      c.unvoiced++;
      if (hz !== null) c.falsePos++;
      continue;
    }
    c.voiced++;
    const b = BINS.findIndex(([, lo, hi]) => truth >= lo && truth < hi);
    byBin[b].n++;
    if (hz === null) { c.miss++; continue; }
    const cents = 1200 * Math.log2(hz / truth);
    const folded = cents - 1200 * Math.round(cents / 1200);
    if (Math.abs(cents) <= 50) { c.right++; byBin[b].right++; errs.push(Math.abs(cents)); }
    else if (Math.abs(folded) <= 50) c.octave++;
    else c.wrong++;
  }
  errs.sort((a, b) => a - b);
  const pct = (v, of) => (of ? `${((100 * v) / of).toFixed(1)}%` : "-");
  return {
    right: pct(c.right, c.voiced), octave: pct(c.octave, c.voiced), wrong: pct(c.wrong, c.voiced), miss: pct(c.miss, c.voiced),
    "false pos": pct(c.falsePos, c.unvoiced), "median cents": errs.length ? errs[errs.length >> 1].toFixed(1) : "-",
    ...Object.fromEntries(BINS.map(([name], i) => [name, pct(byBin[i].right, byBin[i].n)])),
  };
}
const table = (title, rows) => { console.log(`\n=== ${title} ===`); console.table(rows); };
const total = tracks.reduce((a, t) => a + t.signal.length, 0);
console.log(`melodies: ${tracks.length} x 30 s, ${(total / RATE).toFixed(0)} s of audio; truth is pitch at the window centre; ranges E2..A5`);

table("A. baseline: window 2048, hop 1024", [
  { detector: "js yin", ...score(run(yinJs)) },
  { detector: "wasm yin", ...score(run(yinWasm())) },
  { detector: "wasm mpm", ...score(run(mpmWasm())) },
]);

{
  const rows = [];
  for (const window of [1024, 1536, 2048, 3072]) {
    for (const [name, det] of [["yin", yinWasm()], ["mpm", mpmWasm()]]) {
      rows.push({ window, "ms": (window / RATE * 1000).toFixed(1), detector: name, ...score(run(det, { window, hop: 512 })) });
    }
  }
  table("B. window size (hop 512): latency against low-note accuracy", rows);
}

{
  const rows = [];
  for (const decim of [1, 2, 3, 4]) {
    for (const [name, det] of [["yin", yinWasm()], ["mpm", mpmWasm()]]) {
      const frames = run(det, { decim });
      // time the detector on one frame at the reduced rate
      const x = decimate(tracks[0].signal.subarray(0, 48000 * 2), decim);
      const w = Math.round(2048 / decim);
      const f = x.subarray(1000, 1000 + w);
      for (let i = 0; i < 300; i++) det(f, RATE / decim);
      const t0 = performance.now();
      for (let i = 0; i < 2000; i++) det(f, RATE / decim);
      const us = ((performance.now() - t0) * 1000) / 2000;
      rows.push({ "rate Hz": RATE / decim, "samples": w, detector: name, "us/frame": us.toFixed(1), ...score(frames) });
    }
  }
  table("C. downsampling before detection (window 2048 samples at 48 kHz = 42.7 ms)", rows);
}

{
  const rows = [];
  for (const threshold of [0.08, 0.1, 0.15, 0.2, 0.3]) rows.push({ detector: `yin threshold ${threshold}`, ...score(run(yinWasm({ threshold }))) });
  for (const k of [0.8, 0.9, 0.95]) for (const clarity of [0.5, 0.6, 0.7, 0.8]) rows.push({ detector: `mpm k ${k} clarity ${clarity}`, ...score(run(mpmWasm({ k, clarity }))) });
  table("D. thresholds (window 2048, hop 1024)", rows);
}

{
  // post-processing on the detected sequence, at the denser hop of 512
  const medianSmoother = (size) => () => {
    const values = [];
    return (hz) => {
      if (hz === null) { values.length = 0; return null; }
      values.push(hz);
      if (values.length > size) values.shift();
      return [...values].sort((a, b) => a - b)[values.length >> 1];
    };
  };
  const continuity = () => {
    // fix single-frame octave jumps: if a pitch is within 50 cents of 2x or 0.5x the last one, fold it back
    let last = null;
    return (hz) => {
      if (hz === null) { last = null; return null; }
      if (last !== null) {
        const cents = 1200 * Math.log2(hz / last);
        const folded = cents - 1200 * Math.round(cents / 1200);
        if (Math.abs(cents) > 600 && Math.abs(folded) < 50) hz = hz / 2 ** Math.round(cents / 1200);
      }
      last = hz;
      return hz;
    };
  };
  const rows = [];
  for (const [name, det] of [["yin", yinWasm()], ["mpm", mpmWasm()]]) {
    for (const [pname, post] of [["none", null], ["median 3 (current)", medianSmoother(3)], ["median 5", medianSmoother(5)], ["octave continuity", continuity], ["continuity + median 3", () => { const a = continuity(), b = medianSmoother(3)(); return (hz) => b(a(hz)); }]]) {
      rows.push({ detector: name, post: pname, ...score(run(det, { hop: 512, post })) });
    }
  }
  table("E. post-processing (window 2048, hop 512)", rows);
}

{
  // F: is WebAssembly needed at all once the signal is downsampled? Same JS YIN as the player, at 48 and 16 kHz.
  const rows = [];
  for (const decim of [1, 3]) {
    const x = decimate(tracks[0].signal.subarray(0, 48000 * 2), decim);
    const w = Math.round(2048 / decim);
    const f = x.subarray(1000, 1000 + w);
    for (const [name, det] of [["js yin", yinJs], ["wasm yin (simd)", yinWasm()], ["wasm mpm (simd)", mpmWasm()]]) {
      for (let i = 0; i < 300; i++) det(f, RATE / decim);
      const t0 = performance.now();
      for (let i = 0; i < 2000; i++) det(f, RATE / decim);
      const us = ((performance.now() - t0) * 1000) / 2000;
      rows.push({ "rate Hz": RATE / decim, detector: name, "us/frame": us.toFixed(1), "% of a core at 47 frames/s": ((us * 46.875) / 1e4).toFixed(3) });
    }
  }
  // the decimation filter itself, streaming: one hop (1024 samples) per frame
  const hopBlock = tracks[0].signal.subarray(0, 1024);
  for (let i = 0; i < 50; i++) decimate(hopBlock, 3);
  const t0 = performance.now();
  for (let i = 0; i < 500; i++) decimate(hopBlock, 3);
  const us = ((performance.now() - t0) * 1000) / 500;
  rows.push({ "rate Hz": "48000 -> 16000", detector: "decimation filter (1 hop, 49 taps)", "us/frame": us.toFixed(1), "% of a core at 47 frames/s": ((us * 46.875) / 1e4).toFixed(3) });
  table("F. cost with and without downsampling (window 2048 samples at 48 kHz)", rows);
}
