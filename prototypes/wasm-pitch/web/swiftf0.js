// SwiftF0 (the model the notes service uses offline) run live in the browser with ONNX Runtime Web (WASM, one
// thread, no cross-origin isolation needed). Measures time per run and accuracy against how many future frames the
// window includes. Needs dist/swiftf0.onnx (from the swift-f0 wheel, MIT) and loads onnxruntime-web from jsDelivr.
import { makeMelody } from "../melody.mjs";

const out = document.getElementById("out");
const HOP = 256, SR = 16000, LEFT = 11, D = 3;
try {
  ort.env.wasm.wasmPaths = "https://cdn.jsdelivr.net/npm/onnxruntime-web@1.22.0/dist/";
  ort.env.wasm.numThreads = 1;
  const melody = makeMelody({ seed: 1, seconds: 30 });
  // 48 kHz -> 16 kHz with a windowed-sinc low-pass (same filter as the worklet)
  const taps = 16 * D + 1, fc = 0.45 / D, mid = taps >> 1;
  const h = Float32Array.from({ length: taps }, (_, i) => {
    const k = i - mid;
    return (k === 0 ? 2 * fc : Math.sin(2 * Math.PI * fc * k) / (Math.PI * k)) * (0.54 + 0.46 * Math.cos((Math.PI * k) / mid));
  });
  const sig = new Float32Array(Math.floor(melody.signal.length / D));
  for (let o = 0; o < sig.length; o++) {
    let s = 0;
    for (let t = 0; t < taps; t++) { const idx = o * D - mid + t; if (idx >= 0 && idx < melody.signal.length) s += h[t] * melody.signal[idx]; }
    sig[o] = s;
  }
  const n = Math.floor(sig.length / HOP);
  const t0 = performance.now();
  const session = await ort.InferenceSession.create("../dist/swiftf0.onnx", { executionProviders: ["wasm"], graphOptimizationLevel: "all" });
  const loadMs = performance.now() - t0;
  const run = async (buf) => {
    const res = await session.run({
      audio: new ort.Tensor("float32", buf, [1, buf.length]),
      fmin: new ort.Tensor("float32", new Float32Array([70]), []),
      fmax: new ort.Tensor("float32", new Float32Array([900]), []),
    });
    return [res.pitch.data, res.confidence.data];
  };
  const truth = (frame) => melody.f0[Math.min(Math.floor(((frame * HOP + HOP / 2) / SR) * 48000), melody.f0.length - 1)];
  for (let i = 0; i < 20; i++) await run(sig.subarray(0, 3584)); // warm up

  const rows = [];
  for (const look of [1, 2, 4]) {
    const stride = 4;
    let v = 0, right = 0, octave = 0, wrong = 0, miss = 0;
    const times = [], errs = [];
    for (let i = 0; i < n - 12; i += stride) {
      const lo = Math.max(0, i - LEFT);
      const buf = sig.subarray(lo * HOP, (i + look + 1) * HOP);
      const a = performance.now();
      const [p, c] = await run(buf);
      times.push(performance.now() - a);
      const t = truth(i);
      if (t === 0) continue;
      v++;
      if (c[i - lo] < 0.5) { miss++; continue; }
      const cents = 1200 * Math.log2(p[i - lo] / t);
      const folded = cents - 1200 * Math.round(cents / 1200);
      if (Math.abs(cents) <= 50) { right++; errs.push(Math.abs(cents)); }
      else if (Math.abs(folded) <= 50) octave++;
      else wrong++;
    }
    times.sort((a, b) => a - b); errs.sort((a, b) => a - b);
    const pct = (x) => ((100 * x) / v).toFixed(1) + "%";
    rows.push({ lookaheadFrames: look, lookaheadMs: look * 16, window: (LEFT + look + 1) * HOP, medianMsPerRun: times[times.length >> 1].toFixed(2), p95MsPerRun: times[Math.floor(times.length * 0.95)].toFixed(2), right: pct(right), octave: pct(octave), wrong: pct(wrong), miss: pct(miss), medianCents: errs.length ? errs[errs.length >> 1].toFixed(1) : "-" });
  }
  out.textContent = JSON.stringify({ ort: ort.env.versions?.web, loadMs: loadMs.toFixed(0), rows }, null, 1);
  document.title = "done";
} catch (e) {
  out.textContent = "ERROR: " + (e.stack || e);
  document.title = "error";
}
