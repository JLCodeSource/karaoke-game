// The singer's pitch trail (pure: no DOM). Keeps the last few seconds of sung pitch, each sample classed against
// the note it fell in, and splits them into runs the roll draws as coloured lines behind the playhead.

import type { SampleResult } from "./score.js";
import { DEFAULTS as ROLL, type Geometry, type PathRun } from "./roll.js";

export type TrailStatus = "hit" | "close" | "off" | "free";

export interface TrailOptions {
  tolerance: number;
  octaveForgiving: boolean;
  keepSeconds: number;
  maxGap: number;
}

export interface TrailSample {
  t: number;
  midi: number | null;
  status: TrailStatus | null;
}

export interface TrailRun {
  status: string | null;
  points: { t: number; midi: number }[];
}

/** What the scorer reported for a sample (see score.js SampleResult), or null between notes. */
export type TrailResult = Partial<SampleResult> | null;

export interface Trail {
  options: TrailOptions;
  add(t: number, midi: number | null | undefined, result: TrailResult): void;
  reset(): void;
  samples(): TrailSample[];
  last(): TrailSample | null;
  runs(t0: number, t1: number): TrailRun[];
}

export const DEFAULTS: TrailOptions = {
  tolerance: 1.0, // semitones counted as on target (the scorer's tolerance)
  octaveForgiving: true, // draw the pitch in the target's octave, as the scorer judges it
  keepSeconds: 12, // history kept; more than the roll shows behind the playhead
  maxGap: 0.15, // seconds between samples before the line breaks
};

/** "hit" within tolerance, "close" within twice that, "off" beyond; null when nothing was sung. */
export function classify(error: number | null | undefined, tolerance = DEFAULTS.tolerance): "hit" | "close" | "off" | null {
  if (error === undefined || error === null || Number.isNaN(error)) return null;
  const e = Math.abs(error);
  if (e <= tolerance) return "hit";
  if (e <= 2 * tolerance) return "close";
  return "off";
}

/** The pitch moved by whole octaves to within a tritone of `reference`. */
export function foldInto(midi: number, reference: number): number {
  const d = midi - reference;
  return Number((reference + d - 12 * Math.round(d / 12)).toFixed(6));
}

export function createTrail(options: Partial<TrailOptions> = {}): Trail {
  const opt: TrailOptions = { ...DEFAULTS, ...options };
  let samples: TrailSample[] = [];
  let reference: number | null = null; // the last target pitch, for folding between notes

  return {
    options: opt,
    /**
     * Add one sample at song time t (already corrected for latency). `result` is what scorer.addSample returned,
     * with the note's pitch as `target`; null when the time is between notes.
     */
    add(t: number, midi: number | null | undefined, result: TrailResult) {
      if (samples.length && t <= (samples[samples.length - 1]?.t ?? -Infinity)) samples = samples.filter((s) => s.t < t);
      if (result?.target !== undefined) reference = result.target;
      let shown: number | null = null;
      let status: TrailStatus | null = null;
      if (midi !== null && midi !== undefined && !Number.isNaN(midi)) {
        shown = opt.octaveForgiving && reference !== null ? foldInto(midi, reference) : midi;
        status = result ? classify(result.error, opt.tolerance) : "free";
      }
      samples.push({ t, midi: shown, status });
      const cutoff = t - opt.keepSeconds;
      if ((samples[0]?.t ?? Infinity) < cutoff) samples = samples.filter((s) => s.t >= cutoff);
    },
    reset() {
      samples = [];
      reference = null;
    },
    samples: () => samples.slice(),
    /** The newest sample, or null. */
    last: () => samples[samples.length - 1] ?? null,
    /** Runs of voiced samples between t0 and t1, split on silence, long gaps and status changes. */
    runs(t0: number, t1: number) {
      const out: TrailRun[] = [];
      let run: TrailRun | null = null;
      let prev: TrailSample | null = null;
      for (const s of samples) {
        if (s.t < t0 - opt.maxGap || s.t > t1 + opt.maxGap) {
          prev = null;
          run = null;
          continue;
        }
        const before = prev !== null && prev.midi !== null && s.midi !== null && s.t - prev.t <= opt.maxGap ? { t: prev.t, midi: prev.midi } : null;
        if (s.midi === null) run = null;
        else if (run && before && run.status === s.status) run.points.push({ t: s.t, midi: s.midi });
        else {
          run = { status: s.status, points: before ? [before, { t: s.t, midi: s.midi }] : [{ t: s.t, midi: s.midi }] };
          out.push(run);
        }
        prev = s;
      }
      return out;
    },
  };
}

/** Pixel points for runs at playhead time t, using the roll's geometry (fractional pitch sits mid-row). */
export function trailPath(runs: readonly TrailRun[], t: number, { width, height, lo, hi, pxPerSec = ROLL.pxPerSec, playheadFrac = ROLL.playheadFrac }: Geometry): PathRun[] {
  const rowH = height / (hi - lo + 1);
  const px = width * playheadFrac;
  return runs.map((r) => ({
    status: r.status ?? "free",
    points: r.points.map((p) => ({ x: px + (p.t - t) * pxPerSec, y: Math.max(2, Math.min(height - 2, height - (p.midi - lo + 0.5) * rowH)) })),
  }));
}
