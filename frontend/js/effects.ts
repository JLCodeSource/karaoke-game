// Hit effects (pure rules first: no DOM). Which effect a judgement earns, given the combo it leaves behind.

import type { Judgement } from "./judgement.js";

/** How big a moment is, smallest first. */
export type EffectKind = "none" | "small" | "big" | "milestone";

/** A milestone every this many notes in a row. */
export const MILESTONE_EVERY = 10;

/** The effect for a judgement; `combo` is the combo after that note. Only a note that grew the combo can hit a milestone. */
export function effectFor(judgement: Judgement, combo: number): EffectKind {
  if (judgement === "miss") return "none";
  if (judgement === "good") return "small"; // Good holds the combo, so it never reaches a new milestone
  return combo > 0 && combo % MILESTONE_EVERY === 0 ? "milestone" : "big";
}
