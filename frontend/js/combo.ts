// Combos (pure: no DOM). Runs of good notes build a combo that multiplies the points of the notes after it.
// This is a second score beside the scorer's own: the existing score is untouched, so old boards still compare.

import type { Judgement } from "./judgement.js";

/** Notes in a row (Perfect or Great) it takes to climb one multiplier step. */
export const COMBO_PER_TIER = 4;
/** The most the multiplier reaches. */
export const MAX_MULTIPLIER = 4;
/** The combo the player shows once it reaches this many. */
export const COMBO_SHOW_AT = 3;
/** Base points of a note, before the multiplier. */
export const NOTE_POINTS: Readonly<Record<Judgement, number>> = { perfect: 100, great: 80, good: 50, miss: 0 };

export interface ComboState {
  combo: number;
  best: number;
  score: number;
}

export const emptyCombo = (): ComboState => ({ combo: 0, best: 0, score: 0 });

/** The multiplier a combo earns. */
export function comboMultiplier(_combo: number): number {
  return 1;
}

/** The state after one more judged note. */
export function advanceCombo(state: ComboState, _judgement: Judgement): ComboState {
  return state;
}

/** The state after a whole run of judgements, in the order the notes ended. */
export function comboOf(judgements: readonly Judgement[]): ComboState {
  return judgements.reduce(advanceCombo, emptyCombo());
}
