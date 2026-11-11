// Monophonic pitch detection for the microphone (pure). YIN (de Cheveigne & Kawahara, 2002):
// difference function, cumulative mean normalisation, absolute threshold, parabolic interpolation.

export const DEFAULTS = { minHz: 70, maxHz: 900, threshold: 0.15, minRms: 0.01 };

export function rms(frame) {
  let sum = 0;
  for (let i = 0; i < frame.length; i++) sum += frame[i] * frame[i];
  return Math.sqrt(sum / frame.length);
}

/**
 * Detect the fundamental of `frame` (Float32Array). Returns { hz, midi, clarity } or null when the frame is too
 * quiet or has no clear period. The frame must hold at least two periods of the lowest pitch wanted
 * (2048 samples at 48 kHz cover down to about 47 Hz).
 */
export function detectPitch(frame, sampleRate, options = {}) {
  const { minHz, maxHz, threshold, minRms } = { ...DEFAULTS, ...options };
  if (rms(frame) < minRms) return null;
  const half = frame.length >> 1;
  const maxLag = Math.min(half - 1, Math.floor(sampleRate / minHz));
  const minLag = Math.max(2, Math.floor(sampleRate / maxHz));
  if (maxLag <= minLag) return null;

  // d(tau) for tau in [0, maxLag], then the cumulative mean normalised difference
  const d = new Float32Array(maxLag + 1);
  for (let tau = 1; tau <= maxLag; tau++) {
    let sum = 0;
    for (let i = 0; i < half; i++) {
      const delta = frame[i] - frame[i + tau];
      sum += delta * delta;
    }
    d[tau] = sum;
  }
  const cmnd = new Float32Array(maxLag + 1);
  cmnd[0] = 1;
  let running = 0;
  for (let tau = 1; tau <= maxLag; tau++) {
    running += d[tau];
    cmnd[tau] = running > 0 ? (d[tau] * tau) / running : 1;
  }

  let tau = -1;
  for (let t = minLag; t <= maxLag; t++) {
    if (cmnd[t] < threshold) {
      while (t + 1 <= maxLag && cmnd[t + 1] < cmnd[t]) t++;
      tau = t;
      break;
    }
  }
  if (tau < 0) return null;

  // parabolic interpolation around the minimum for sub-sample precision
  let better = tau;
  if (tau > 1 && tau < maxLag) {
    const a = cmnd[tau - 1];
    const b = cmnd[tau];
    const c = cmnd[tau + 1];
    const denom = a - 2 * b + c;
    if (denom !== 0) better = tau + (a - c) / (2 * denom);
  }
  const hz = sampleRate / better;
  if (hz < minHz || hz > maxHz) return null;
  return { hz, midi: 69 + 12 * Math.log2(hz / 440), clarity: 1 - cmnd[tau] };
}

/** Median of the last few values, to take out single-frame octave jumps. */
export function createSmoother(size = 3) {
  const values = [];
  return (value) => {
    if (value === null) {
      values.length = 0;
      return null;
    }
    values.push(value);
    if (values.length > size) values.shift();
    const sorted = [...values].sort((a, b) => a - b);
    return sorted[sorted.length >> 1];
  };
}
