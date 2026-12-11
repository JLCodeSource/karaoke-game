// One singer's part of a song: their own scorer and pitch trail, and the result those add up to.
import { comboOf, type ComboResult } from "./combo.js";
import { judgementsUpTo, tallyJudgements, type Tally } from "./judgement.js";
import { createScorer, type Summary } from "./score.js";
import { createTrail, type Trail } from "./trail.js";
import type { Note } from "./types.js";

export interface SingerResult {
  summary: Summary;
  judgements: Tally;
  combo: ComboResult;
}

export interface SingerTrack {
  name: string;
  trail: Trail;
  /** The newest pitch heard, null when silent. */
  midi(): number | null;
  /** A pitch report at song time `at` (the capture's own delay already taken off). */
  sample(at: number, midi: number | null): void;
  /** Whether any note has been voiced. */
  voiced(): boolean;
  result(): SingerResult;
}

export function createSingerTrack(notes: readonly Note[], name: string, latency: number): SingerTrack {
  const scorer = createScorer(notes, { latency });
  const trail = createTrail({ tolerance: scorer.options.tolerance, octaveForgiving: scorer.options.octaveForgiving });
  let heard: number | null = null;
  return {
    name,
    trail,
    midi: () => heard,
    sample(at, midi) {
      heard = midi;
      trail.add(at - scorer.options.latency, midi, scorer.addSample(at, midi));
    },
    voiced: () => notes.some((_, i) => scorer.noteResult(i).meanError !== null),
    result() {
      const { best, score } = comboOf(judgementsUpTo(notes, scorer));
      return { summary: scorer.summary(), judgements: tallyJudgements(notes, scorer), combo: { best, score } };
    },
  };
}
