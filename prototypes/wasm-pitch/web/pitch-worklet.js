// AudioWorklet that detects pitch itself and posts only { hz, clarity, c } (c = input-sample index of the window
// centre), so the main thread does no DSP. Modes: "none" (capture only), "js-yin" (frontend/js/pitch.js),
// "wasm-yin" and "wasm-mpm" (dist/pitch_*.wasm, instantiated synchronously from bytes passed in processorOptions;
// no wasm-bindgen glue, so no TextDecoder polyfill). Optional decimation by `decim` (a divisor of 128) with a
// windowed-sinc low-pass before detection.
import { detectPitch } from "../../../frontend/js/pitch.js";

class WasmPitch extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const o = options.processorOptions;
    this.mode = o.mode;
    this.decim = o.decim ?? 1;
    this.rate = sampleRate / this.decim;
    this.w = Math.round(o.window / this.decim);
    this.hop = Math.round(o.hop / this.decim);
    this.ring = new Float32Array(this.w);
    this.head = 0;
    this.valid = 0;
    this.since = 0;
    if (o.wasm) {
      const instance = new WebAssembly.Instance(new WebAssembly.Module(o.wasm), {});
      this.x = instance.exports;
      this.wasmFrame = new Float32Array(this.x.memory.buffer, this.x.frame_ptr(), this.x.frame_capacity());
    }
    this.jsFrame = new Float32Array(this.w);
    if (this.decim > 1) {
      const taps = 16 * this.decim + 1, fc = 0.45 / this.decim;
      this.mid = taps >> 1;
      this.taps = taps;
      this.h = Float32Array.from({ length: taps }, (_, i) => {
        const k = i - this.mid;
        const sinc = k === 0 ? 2 * fc : Math.sin(2 * Math.PI * fc * k) / (Math.PI * k);
        return sinc * (0.54 + 0.46 * Math.cos((Math.PI * k) / this.mid));
      });
      this.buf = new Float32Array(taps - 1 + 128);
    }
  }

  push(sample, centreInput) {
    this.ring[this.head] = sample;
    this.head = this.head + 1 === this.w ? 0 : this.head + 1;
    if (this.valid < this.w) this.valid++;
    if (++this.since < this.hop || this.valid < this.w) return;
    this.since = 0;
    if (this.mode === "none") return;
    const out = this.mode === "js-yin" ? this.jsFrame : this.wasmFrame;
    out.set(this.ring.subarray(this.head), 0);
    out.set(this.ring.subarray(0, this.head), this.w - this.head);
    let hz = 0, clarity = 0;
    if (this.mode === "js-yin") {
      const f = detectPitch(this.jsFrame, this.rate);
      if (f) { hz = f.hz; clarity = f.clarity; }
    } else if (this.mode === "wasm-yin") {
      hz = this.x.detect_yin(this.w, this.rate, 70, 900, 0.15, 0.01);
      clarity = this.x.last_clarity();
    } else {
      hz = this.x.detect_mpm(this.w, this.rate, 70, 900, 0.9, 0.6, 0.01);
      clarity = this.x.last_clarity();
    }
    // the newest sample in the window is centred `mid` input samples before the newest input; the window centre
    // is half a window earlier still
    this.port.postMessage({ hz: hz > 0 ? hz : null, clarity, c: centreInput - ((this.w >> 1) * this.decim) });
  }

  process(inputs) {
    const input = inputs[0]?.[0];
    if (!input) return true;
    const start = currentFrame;
    if (this.decim === 1) {
      for (let i = 0; i < input.length; i++) this.push(input[i], start + i);
      return true;
    }
    const keep = this.taps - 1;
    this.buf.set(input, keep);
    for (let o = 0; o < input.length / this.decim; o++) {
      let s = 0;
      const at = o * this.decim;
      for (let t = 0; t < this.taps; t++) s += this.h[t] * this.buf[at + t];
      // buf[0] is input index start - keep, so this output is centred on input index start - keep + at + mid
      this.push(s, start - keep + at + this.mid);
    }
    this.buf.copyWithin(0, input.length, input.length + keep);
    return true;
  }
}

registerProcessor("wasm-pitch", WasmPitch);
