// Renders a synthetic sung melody through AudioWorklets in an OfflineAudioContext (deterministic, no microphone,
// faster than real time) and compares the worklet configurations: accuracy against the known pitch, and the
// wall-clock render time as a measure of how much work each configuration puts on the audio thread.
import { makeMelody } from "../melody.mjs";
import { detectPitch } from "../../../frontend/js/pitch.js";

const RATE = 48000, SECONDS = 30;
const out = document.getElementById("out");
const log = (s) => { out.textContent += "\n" + s; };
const melody = makeMelody({ seed: 1, seconds: SECONDS, rate: RATE });
const wasmBytes = {
  simd: await (await fetch("../dist/pitch_simd.wasm")).arrayBuffer(),
  scalar: await (await fetch("../dist/pitch_scalar.wasm")).arrayBuffer(),
};

function score(frames) {
  let voiced = 0, right = 0, octave = 0, wrong = 0, miss = 0, unvoiced = 0, falsePos = 0;
  const errs = [];
  for (const { c, hz } of frames) {
    const truth = melody.f0[Math.max(0, Math.min(melody.f0.length - 1, c))];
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
  const pct = (v, of) => (of ? ((100 * v) / of).toFixed(1) + "%" : "-");
  return { frames: frames.length, right: pct(right, voiced), octave: pct(octave, voiced), wrong: pct(wrong, voiced), miss: pct(miss, voiced), falsePos: pct(falsePos, unvoiced), medianCents: errs.length ? errs[errs.length >> 1].toFixed(1) : "-" };
}

async function render(name, build) {
  const ctx = new OfflineAudioContext(1, melody.signal.length, RATE);
  const buffer = ctx.createBuffer(1, melody.signal.length, RATE);
  buffer.copyToChannel(melody.signal, 0);
  const source = ctx.createBufferSource();
  source.buffer = buffer;
  const frames = [];
  let mainThreadMs = 0;
  const node = await build(ctx, frames, (ms) => { mainThreadMs += ms; });
  source.connect(node);
  node.connect(ctx.destination);
  source.start();
  const t0 = performance.now();
  await ctx.startRendering();
  const wall = performance.now() - t0;
  await new Promise((r) => setTimeout(r, 300)); // let the last messages arrive
  return { name, renderMs: wall.toFixed(0), "x realtime": (SECONDS * 1000 / wall).toFixed(0), mainThreadMs: mainThreadMs.toFixed(1), ...score(frames) };
}

const pitchNode = (mode, { decim = 1, window = 2048, hop = 1024, wasm } = {}) => async (ctx, frames) => {
  await ctx.audioWorklet.addModule("pitch-worklet.js");
  const node = new AudioWorkletNode(ctx, "wasm-pitch", {
    numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1],
    processorOptions: { mode, decim, window, hop, wasm: wasm ? wasm.slice(0) : undefined },
  });
  node.port.onmessage = ({ data }) => frames.push(data);
  return node;
};

// what the player does today: frame-capture.js posts 2048-sample windows, the main thread runs JS YIN
const baseline = async (ctx, frames, addMs) => {
  await ctx.audioWorklet.addModule("../../../frontend/services/frame-capture.js");
  const node = new AudioWorkletNode(ctx, "frame-capture", {
    numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1],
    processorOptions: { frameSize: 2048, hop: 1024 },
  });
  node.port.onmessage = ({ data }) => {
    const t0 = performance.now();
    const f = detectPitch(data.frame, RATE);
    addMs(performance.now() - t0);
    frames.push({ hz: f ? f.hz : null, c: Math.round(data.contextTime * RATE) - 1024 });
  };
  return node;
};

const runs = [
  ["current: capture worklet + JS YIN on main thread", baseline],
  ["worklet, capture only (no detection)", pitchNode("none")],
  ["worklet + JS YIN, 48 kHz", pitchNode("js-yin")],
  ["worklet + JS YIN, 12 kHz", pitchNode("js-yin", { decim: 4 })],
  ["worklet + wasm YIN scalar, 48 kHz", pitchNode("wasm-yin", { wasm: wasmBytes.scalar })],
  ["worklet + wasm YIN SIMD, 48 kHz", pitchNode("wasm-yin", { wasm: wasmBytes.simd })],
  ["worklet + wasm YIN SIMD, 12 kHz", pitchNode("wasm-yin", { wasm: wasmBytes.simd, decim: 4 })],
  ["worklet + wasm MPM SIMD, 48 kHz", pitchNode("wasm-mpm", { wasm: wasmBytes.simd })],
  ["worklet + wasm MPM SIMD, 12 kHz", pitchNode("wasm-mpm", { wasm: wasmBytes.simd, decim: 4 })],
  ["worklet + wasm MPM SIMD, 12 kHz, window 1536, hop 512", pitchNode("wasm-mpm", { wasm: wasmBytes.simd, decim: 4, window: 1536, hop: 512 })],
];

const results = [];
try {
  for (const pass of [1, 2]) {
    // two passes: the second is warmed up (JIT, caches); report it, keep the first for the record
    for (const [name, build] of runs) {
      const r = await render(name, build);
      if (pass === 2) results.push(r);
      log(`pass ${pass}: ${name}: ${r.renderMs} ms`);
    }
  }
  window.__results = results;
  out.textContent = JSON.stringify({ userAgent: navigator.userAgent, results }, null, 1);
  document.title = "done";
} catch (e) {
  out.textContent = "ERROR: " + e.stack;
  document.title = "error";
}
