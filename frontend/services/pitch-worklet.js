// AudioWorklet that finds the singer's pitch itself, so the main thread does no signal processing.
//
// Microphone samples are low-passed and decimated to about 16 kHz, kept in a ring buffer, and every hop a 32 ms
// window goes through the McLeod pitch method (MPM). The voicing gate is MPM's clarity (the height of the chosen
// normalised-autocorrelation peak) plus a loudness floor. The node posts { hz, clarity, rms, centreFrame } per hop:
// hz is null when unvoiced; centreFrame is the input-sample index the window is centred on.
//
// Why these choices: prototypes/wasm-pitch/README.md (synthetic audio): MPM was more accurate than YIN, 16 kHz loses
// nothing measurable, a 1536-sample window at 48 kHz is as good as 2048, and doing this here instead of on the main
// thread took the cost from about 35% to 3% of a throttled core. Not yet checked: real voices, Firefox.
//
// This file has no imports (module imports inside worklets are unreliable in some browsers). The pure parts are
// exported so the unit tests can load the same file in Node.

export const SETTINGS = {
  targetRate: 16000, // decimate to about this rate
  windowSeconds: 0.032, // 1536 samples at 48 kHz
  hopSeconds: 0.01,
  minHz: 70,
  maxHz: 900,
  k: 0.9, // pick the first NSDF peak within this fraction of the highest
  minClarity: 0.6, // voicing gate: weaker peaks are unvoiced
  minRms: 0.01, // voicing gate: quieter windows are silence
};

/** Low-pass (windowed sinc, Hamming) and keep every `factor`-th sample; works on blocks of any length. */
export class Decimator {
  constructor(factor, tapsPerFactor = 16) {
    this.factor = factor;
    const taps = tapsPerFactor * factor + 1;
    const mid = taps >> 1;
    const cutoff = 0.45 / factor; // just under the new Nyquist
    this.h = Float32Array.from({ length: taps }, (_, i) => {
      const k = i - mid;
      const sinc = k === 0 ? 2 * cutoff : Math.sin(2 * Math.PI * cutoff * k) / (Math.PI * k);
      return sinc * (0.54 + 0.46 * Math.cos((Math.PI * k) / mid));
    });
    this.delay = mid; // input samples between an output's centre and the newest sample it used
    this.taps = taps;
    // circular history written twice, so the newest `taps` samples are always contiguous at buf[pos + 1 .. pos + taps]
    this.buf = new Float32Array(2 * taps);
    this.pos = 0;
    this.filled = 0;
    this.phase = 0; // input samples since the last output
  }

  /** Feed a block; returns the outputs it completed (possibly none). */
  process(block) {
    const out = [];
    const { h, buf, taps, factor } = this;
    for (let i = 0; i < block.length; i++) {
      this.pos = this.pos + 1 === taps ? 0 : this.pos + 1;
      buf[this.pos] = block[i];
      buf[this.pos + taps] = block[i];
      if (this.filled < taps) this.filled++;
      if (++this.phase < factor) continue;
      this.phase = 0;
      if (this.filled < taps) continue;
      const start = this.pos + 1;
      let sum = 0;
      for (let t = 0; t < taps; t++) sum += h[t] * buf[start + t];
      out.push(sum);
    }
    return out;
  }
}

/** Fixed-length window over a stream: push samples, and copy the latest `size` out in order. */
export class RingWindow {
  constructor(size) {
    this.data = new Float32Array(size);
    this.head = 0;
    this.count = 0;
  }

  push(sample) {
    this.data[this.head] = sample;
    this.head = (this.head + 1) % this.data.length;
    if (this.count < this.data.length) this.count++;
  }

  get full() {
    return this.count === this.data.length;
  }

  copyTo(frame) {
    const { data, head } = this;
    frame.set(data.subarray(head), 0);
    frame.set(data.subarray(0, head), data.length - head);
    return frame;
  }
}

export function rmsOf(frame) {
  let sum = 0;
  for (let i = 0; i < frame.length; i++) sum += frame[i] * frame[i];
  return Math.sqrt(sum / frame.length);
}

/**
 * McLeod pitch method on one window. Returns { hz, clarity } or null when silent or unvoiced.
 * NSDF n'(tau) = 2 r'(tau) / m'(tau); the first key maximum within k of the highest is the period; parabolic
 * interpolation refines it. Port of prototypes/wasm-pitch/src/lib.rs detect_mpm, except that a first peak above
 * maxHz gives null instead of falling through to its subharmonic.
 */
export function detectMpm(frame, sampleRate, options = {}) {
  const { minHz, maxHz, k, minClarity, minRms } = { ...SETTINGS, ...options };
  const n = frame.length;
  if (n < 8 || rmsOf(frame) < minRms) return null;
  const maxLag = Math.min((n >> 1) - 1, Math.floor(sampleRate / minHz));
  const minLag = Math.max(2, Math.floor(sampleRate / maxHz));
  if (maxLag <= minLag) return null;

  const nsdf = new Float32Array(maxLag + 2);
  let m = 0;
  for (let i = 0; i < n; i++) m += frame[i] * frame[i];
  m *= 2;
  nsdf[0] = 1;
  for (let tau = 1; tau <= maxLag; tau++) {
    const lead = frame[tau - 1];
    const tail = frame[n - tau];
    m -= lead * lead + tail * tail;
    let r = 0;
    for (let i = 0; i < n - tau; i++) r += frame[i] * frame[i + tau];
    nsdf[tau] = m > 1e-12 ? (2 * r) / m : 0;
  }

  // key maxima: the highest point of each positive region after the lobe around lag 0
  const peaks = [];
  let tau = 1;
  while (tau <= maxLag && nsdf[tau] > 0) tau++;
  while (tau <= maxLag) {
    while (tau <= maxLag && nsdf[tau] <= 0) tau++;
    if (tau > maxLag) break;
    let at = tau;
    let best = nsdf[tau];
    while (tau <= maxLag && nsdf[tau] > 0) {
      if (nsdf[tau] > best) {
        best = nsdf[tau];
        at = tau;
      }
      tau++;
    }
    peaks.push([at, best]);
  }
  if (!peaks.length) return null;
  const highest = Math.max(...peaks.map((p) => p[1]));
  const chosen = peaks.find((p) => p[1] >= k * highest);
  // A period shorter than minLag means a pitch above maxHz: report nothing rather than a subharmonic of it.
  if (!chosen || chosen[0] < minLag || chosen[1] < minClarity) return null;

  const [at, height] = chosen;
  let lag = at;
  let peak = height;
  if (at > 1 && at < maxLag) {
    const a = nsdf[at - 1];
    const b = nsdf[at];
    const c = nsdf[at + 1];
    const denom = a - 2 * b + c;
    if (denom !== 0) {
      const shift = (0.5 * (a - c)) / denom;
      lag = at + shift;
      peak = b - 0.25 * (a - c) * shift;
    }
  }
  const hz = sampleRate / lag;
  if (hz < minHz || hz > maxHz) return null;
  return { hz, clarity: Math.min(1, peak) };
}

/**
 * Everything between microphone samples and pitch reports, without the AudioWorklet: push blocks at `sampleRate`,
 * get { hz, clarity, rms, centreFrame } for every hop. `centreFrame` counts input samples from the first push.
 */
export class PitchTracker {
  constructor(sampleRate, settings = {}) {
    this.settings = { ...SETTINGS, ...settings };
    const factor = Math.max(1, Math.round(sampleRate / this.settings.targetRate));
    this.decimator = factor > 1 ? new Decimator(factor) : null;
    this.factor = factor;
    this.rate = sampleRate / factor;
    const size = Math.round(this.settings.windowSeconds * this.rate);
    this.window = new RingWindow(size);
    this.frame = new Float32Array(size);
    this.hop = Math.max(1, Math.round(this.settings.hopSeconds * this.rate));
    this.since = 0;
    this.outputs = 0; // decimated samples produced so far
    // input samples between the window's centre and the newest input sample used
    this.lag = (size / 2) * factor + (this.decimator ? this.decimator.delay : 0);
  }

  /** How long after a sound the report about it is made, in seconds (half the window plus the filter delay). */
  get delaySeconds() {
    return this.lag / (this.rate * this.factor);
  }

  push(block) {
    const samples = this.decimator ? this.decimator.process(block) : block;
    const reports = [];
    for (let i = 0; i < samples.length; i++) {
      this.window.push(samples[i]);
      this.outputs++;
      if (++this.since < this.hop || !this.window.full) continue;
      this.since = 0;
      this.window.copyTo(this.frame);
      const found = detectMpm(this.frame, this.rate, this.settings);
      const newestInput = this.outputs * this.factor;
      reports.push({
        hz: found ? found.hz : null,
        clarity: found ? found.clarity : 0,
        rms: rmsOf(this.frame),
        centreFrame: newestInput - this.lag,
      });
    }
    return reports;
  }
}

// --- the worklet itself (only when loaded by an AudioContext) ---------------------------------------------------

if (typeof registerProcessor === "function") {
  class PitchWorklet extends AudioWorkletProcessor {
    constructor(options) {
      super();
      this.tracker = new PitchTracker(sampleRate, options.processorOptions ?? {});
      this.started = null; // currentFrame of the first block, to turn tracker indices into context frames
      this.port.postMessage({ type: "ready", delaySeconds: this.tracker.delaySeconds, rate: this.tracker.rate });
    }

    process(inputs) {
      const channel = inputs[0]?.[0];
      if (!channel) return true;
      if (this.started === null) this.started = currentFrame;
      for (const report of this.tracker.push(channel)) {
        this.port.postMessage({ type: "pitch", ...report, contextTime: (this.started + report.centreFrame) / sampleRate });
      }
      return true;
    }
  }
  registerProcessor("pitch-worklet", PitchWorklet);
}
