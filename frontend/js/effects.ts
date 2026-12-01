// Hit effects (pure rules first: no DOM). Which effect a judgement earns, given the combo it leaves behind.

import type { Judgement } from "./judgement.js";

/** How big a moment is, smallest first. */
export type EffectKind = "none" | "small" | "big" | "milestone";

/** A milestone every this many notes in a row. */
export const MILESTONE_EVERY = 10;

/** The effect for a judgement; `combo` is the combo after that note. */
export function effectFor(_judgement: Judgement, _combo: number): EffectKind {
  return "none";
}
