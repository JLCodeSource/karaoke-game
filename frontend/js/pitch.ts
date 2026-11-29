// Monophonic pitch detection for the microphone (pure). YIN (de Cheveigne & Kawahara, 2002):
// difference function, cumulative mean normalisation, absolute threshold, parabolic interpolation.

export interface PitchOptions {
  minHz: number;
  maxHz: number;
  threshold: number;
  minRms: number;
}

export interface PitchResult {
  hz: number;
  midi: number;
  clarity: number;
}

export const DEFAULTS: PitchOptions = { minHz: 70, maxHz: 900, threshold: 0.15, minRms: 0.01 };

export function rms(frame: ArrayLike<number>): number {
  let sum = 0;
  for (let i = 0; i < frame.length; i++) sum += (frame[i] ?? 0) * (frame[i] ?? 0);
  return Math.sqrt(sum / frame.length);
}

/** The cumulative mean normalised difference d'(tau) of the first `half` samples, for tau in [0, maxLag]. */
function cumulativeMeanNormalisedDifference(frame: Float32Array, half: number, maxLag: number): Float32Array {
  const d = new Float32Array(maxLag + 1);
  for (let tau = 1; tau <= maxLag; tau++) {
    let sum = 0;
    for (let i = 0; i < half; i++) {
      const delta = (frame[i] ?? 0) - (frame[i + tau] ?? 0);
      sum += delta * delta;
    }
    d[tau] = sum;
  }
  const cmnd = new Float32Array(maxLag + 1);
  cmnd[0] = 1;
  let running = 0;
  for (let tau = 1; tau <= maxLag; tau++) {
    running += d[tau] ?? 0;
    cmnd[tau] = running > 0 ? ((d[tau] ?? 0) * tau) / running : 1;
  }
  return cmnd;
}

/**
 * Detect the fundamental of `frame` (Float32Array). Returns { hz, midi, clarity } or null when the frame is too
 * quiet or has no clear period. The frame must hold at least two periods of the lowest pitch wanted
 * (2048 samples at 48 kHz cover down to about 47 Hz).
 */
export function detectPitch(frame: Float32Array, sampleRate: number, options: Partial<PitchOptions> = {}): PitchResult | null {
  const { minHz, maxHz, threshold, minRms } = { ...DEFAULTS, ...options };
  if (rms(frame) < minRms) return null;
  const half = frame.length >> 1;
  const maxLag = Math.min(half - 1, Math.floor(sampleRate / minHz));
  const minLag = Math.max(2, Math.floor(sampleRate / maxHz));
  if (maxLag <= minLag) return null;

  const cmnd = cumulativeMeanNormalisedDifference(frame, half, maxLag);

  // Search from the shortest lag: a tone above maxHz dips at a lag below minLag, and must not be read as the
  // subharmonic that dips at a multiple of it.
  let tau = -1;
  for (let t = 2; t <= maxLag; t++) {
    if ((cmnd[t] ?? 1) < threshold) {
      while (t + 1 <= maxLag && (cmnd[t + 1] ?? 1) < (cmnd[t] ?? 1)) t++;
      tau = t;
      break;
    }
  }
  if (tau < minLag) return null;

  // parabolic interpolation around the minimum for sub-sample precision
  let better = tau;
  if (tau > 1 && tau < maxLag) {
    const a = cmnd[tau - 1] ?? 1;
    const b = cmnd[tau] ?? 1;
    const c = cmnd[tau + 1] ?? 1;
    const denom = a - 2 * b + c;
    if (denom !== 0) better = tau + (a - c) / (2 * denom);
  }
  const hz = sampleRate / better;
  if (hz < minHz || hz > maxHz) return null;
  return { hz, midi: 69 + 12 * Math.log2(hz / 440), clarity: 1 - (cmnd[tau] ?? 1) };
}

/** Median of the last few values, to take out single-frame octave jumps. */
export function createSmoother(size = 3): (value: number | null) => number | null {
  const values: number[] = [];
  return (value) => {
    if (value === null) {
      values.length = 0;
      return null;
    }
    values.push(value);
    if (values.length > size) values.shift();
    const sorted = [...values].sort((a, b) => a - b);
    return sorted[sorted.length >> 1] ?? null;
  };
}
