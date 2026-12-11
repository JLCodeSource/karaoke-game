// One singer's part of a song: their own scorer and pitch trail, and the result those add up to.
import type { ComboResult } from "./combo.js";
import type { Tally } from "./judgement.js";
import type { Summary } from "./score.js";
import type { Trail } from "./trail.js";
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

export function createSingerTrack(_notes: readonly Note[], name: string, _latency: number): SingerTrack {
  return { name } as SingerTrack;
}
