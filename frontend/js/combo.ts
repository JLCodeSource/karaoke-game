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

/** What is kept with a result: the best combo and the combo score. */
export interface ComboResult {
  best: number;
  score: number;
}

export const emptyCombo = (): ComboState => ({ combo: 0, best: 0, score: 0 });

/** The multiplier a combo earns: one more step per COMBO_PER_TIER notes, up to MAX_MULTIPLIER. */
export function comboMultiplier(combo: number): number {
  return Math.min(MAX_MULTIPLIER, 1 + Math.floor(combo / COMBO_PER_TIER));
}

/** The state after one more judged note: it scores at the multiplier the combo had before it. */
export function advanceCombo({ combo, best, score }: ComboState, judgement: Judgement): ComboState {
  const points = NOTE_POINTS[judgement] * comboMultiplier(combo);
  if (judgement === "miss") return { combo: 0, best, score: score + points };
  const next = judgement === "good" ? combo : combo + 1; // Good holds the combo
  return { combo: next, best: Math.max(best, next), score: score + points };
}

/** The state after a whole run of judgements, in the order the notes ended. */
export function comboOf(judgements: readonly Judgement[]): ComboState {
  return judgements.reduce(advanceCombo, emptyCombo());
}

/** "5 in a row", with the multiplier once there is one: "9 in a row · x3". */
export function formatCombo(combo: number): string {
  const multiplier = comboMultiplier(combo);
  return `${combo} in a row${multiplier > 1 ? ` · x${multiplier}` : ""}`;
}

/** "Best combo 12 · Combo score 3400". */
export const formatComboResult = ({ best, score }: ComboResult): string => `Best combo ${best} · Combo score ${score}`;
