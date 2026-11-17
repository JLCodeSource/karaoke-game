// Stress test of the sample rate used for detection: does 16, 12 or 8 kHz lose accuracy against 48 kHz when the
// signal is harder than the clean synthetic melody? Degradations are applied at 48 kHz (as a real microphone path
// would deliver them) and then the signal is decimated, as the worklet does. Run with ./bench.sh stress.mjs
import { readFile } from "node:fs/promises";
import { detectPitch } from "../../frontend/js/pitch.js";
import { makeMelody, makeRng, truthAt } from "./melody.mjs";

const RATE = 48000;
const { instance } = await WebAssembly.instantiate(await readFile(new URL("./dist/pitch_simd.wasm", import.meta.url)), {});
const wx = instance.exports;
const frameBuf = new Float32Array(wx.memory.buffer, wx.frame_ptr(), wx.frame_capacity());
const yinJs = (s, sr) => detectPitch(s, sr)?.hz ?? null;
const mpm = (s, sr) => {
  frameBuf.set(s);
  const hz = wx.detect_mpm(s.length, sr, 70, 900, 0.9, 0.6, 0.01);
  return hz > 0 ? hz : null;
};
const DETECTORS = [["js yin", yinJs], ["wasm mpm", mpm]];
const DECIMS = [1, 2, 3, 4, 6];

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

/** RBJ biquad high-pass; apply twice for a 4th-order slope. */
function highpass(x, hz, q = 0.707) {
  const w = (2 * Math.PI * hz) / RATE, cos = Math.cos(w), alpha = Math.sin(w) / (2 * q);
  const a0 = 1 + alpha, b0 = (1 + cos) / 2 / a0, b1 = -(1 + cos) / a0, b2 = b0;
  const a1 = (-2 * cos) / a0, a2 = (1 - alpha) / a0;
  const y = new Float32Array(x.length);
  let x1 = 0, x2 = 0, y1 = 0, y2 = 0;
  for (let i = 0; i < x.length; i++) {
    const v = b0 * x[i] + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2;
    x2 = x1; x1 = x[i]; y2 = y1; y1 = v; y[i] = v;
  }
  return y;
}
const rms = (x) => Math.sqrt(x.reduce((a, v) => a + v * v, 0) / x.length);
const addNoise = (x, snrDb, seed) => {
  const { gauss } = makeRng(seed);
  const sigma = rms(x) / 10 ** (snrDb / 20);
  return x.map((v) => v + sigma * gauss());
};
const addHum = (x, amp) => x.map((v, i) => v + amp * (Math.sin((2 * Math.PI * 50 * i) / RATE) + 0.5 * Math.sin((2 * Math.PI * 150 * i) / RATE)));
const clip = (x, level) => x.map((v) => Math.max(-level, Math.min(level, v)) / level * 0.8);
const gain = (x, g) => x.map((v) => v * g);

function frames(track, signal, detector, decim, window = 2048, hop = 1024) {
  const x = decimate(signal, decim);
  const rate = RATE / decim, w = Math.round(window / decim), h = Math.round(hop / decim);
  const out = [];
  for (let start = 0; start + w <= x.length; start += h) {
    const centre = (start + (w >> 1)) * decim;
    out.push({ truth: truthAt(track.f0, centre), hz: detector(x.subarray(start, start + w), rate) });
  }
  return out;
}

function score(fr) {
  let voiced = 0, right = 0, octave = 0, wrong = 0, miss = 0, unvoiced = 0, falsePos = 0;
  const errs = [];
  for (const { truth, hz } of fr) {
    if (truth === 0) { unvoiced++; if (hz !== null) falsePos++; continue; }
    voiced++;
    if (hz === null) { miss++; continue; }
    const cents = 1200 * Math.log2(hz / truth);
    const folded = cents - 1200 * Math.round(cents / 1200);
    if (Math.abs(cents) <= 50) { right++; errs.push(Math.abs(cents)); }
    else if (Math.abs(folded) <= 50) octave++;
    else wrong++;
  }
  errs.sort((a, b) => a - b);
  return { voiced, right, octave, wrong, miss, falsePos, unvoiced, median: errs.length ? errs[errs.length >> 1] : NaN };
}
const pct = (v, of) => (of ? `${((100 * v) / of).toFixed(1)}%` : "-");

const tracks = {
  mid: [1, 2].map((seed) => makeMelody({ seed, seconds: 20 })),
  high: [3, 4].map((seed) => makeMelody({ seed, seconds: 20, low: 69, high: 79 })), // A4..G5, about 440-784 Hz
  low: [5, 6].map((seed) => makeMelody({ seed, seconds: 20, low: 40, high: 52 })), // E2..E3, about 82-165 Hz
};
const conditions = [
  ["clean, E2-A5", "mid", (x) => x],
  ["high voice only, 440-784 Hz", "high", (x) => x],
  ["low voice only, 82-165 Hz", "low", (x) => x],
  ["low voice, 4th-order high-pass at 300 Hz (weak fundamental)", "low", (x) => highpass(highpass(x, 300), 300)],
  ["mid, white noise at 20 dB SNR", "mid", (x) => addNoise(x, 20, 11)],
  ["mid, white noise at 10 dB SNR", "mid", (x) => addNoise(x, 10, 12)],
  ["mid, white noise at 3 dB SNR", "mid", (x) => addNoise(x, 3, 13)],
  ["mid, mains hum (50/150 Hz) at 0.15", "mid", (x) => addHum(x, 0.15)],
  ["mid, hard clipping at 25% of peak", "mid", (x) => clip(x, 0.25)],
  ["mid, quiet (gain 0.05)", "mid", (x) => gain(x, 0.05)],
];

console.log("window 2048 samples at 48 kHz (42.7 ms) and hop 1024 at every rate; truth is the pitch at the window centre");
const results = {};
for (const [name, set, degrade] of conditions) {
  const rows = [];
  const degraded = tracks[set].map((t) => ({ t, s: degrade(t.signal) }));
  for (const [dname, det] of DETECTORS) {
    const row = { detector: dname };
    for (const d of DECIMS) {
      const all = degraded.flatMap(({ t, s }) => frames(t, s, det, d));
      const sc = score(all);
      row[`${RATE / d / 1000} kHz`] = `${pct(sc.right, sc.voiced)} (${sc.median.toFixed(1)}c, fp ${pct(sc.falsePos, sc.unvoiced)})`;
    }
    rows.push(row);
  }
  console.log(`\n=== ${name} === cell: right% (median cents error, false positives on unvoiced)`);
  console.table(rows);
  results[name] = rows;
}

// Resolution test: steady harmonic tones across the range, max and median cents error per rate.
console.log("\n=== steady tones 80-880 Hz in 20 cent steps of detuning, 6 harmonics: cents error against rate ===");
const rows = [];
for (const [dname, det] of DETECTORS) {
  for (const d of DECIMS) {
    const errs = [];
    const bands = { "80-200": [], "200-500": [], "500-880": [] };
    for (let f = 80; f <= 880; f *= 2 ** (1 / 36)) {
      const n = RATE * 0.1;
      const x = new Float32Array(n);
      for (let i = 0; i < n; i++) for (let h = 1; h <= 6; h++) x[i] += Math.sin((2 * Math.PI * f * h * i) / RATE) / h;
      const y = decimate(x, d);
      const w = Math.round(2048 / d), rate = RATE / d;
      const hz = det(y.subarray(Math.floor(y.length / 2 - w / 2), Math.floor(y.length / 2 - w / 2) + w), rate);
      const e = hz === null ? 1200 : Math.abs(1200 * Math.log2(hz / f));
      errs.push(e);
      const b = f < 200 ? "80-200" : f < 500 ? "200-500" : "500-880";
      bands[b].push(e);
    }
    const med = (a) => [...a].sort((p, q) => p - q)[a.length >> 1].toFixed(2);
    rows.push({ detector: dname, rate: `${RATE / d / 1000} kHz`, "max error cents": Math.max(...errs).toFixed(1), "median 80-200": med(bands["80-200"]), "median 200-500": med(bands["200-500"]), "median 500-880": med(bands["500-880"]) });
  }
}
console.table(rows);
