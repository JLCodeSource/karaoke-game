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

/** Particles a burst throws, by effect. */
export const BURST_SIZE: Readonly<Record<EffectKind, number>> = { none: 0, small: 6, big: 14, milestone: 36 };
/** The most particles alive at once: a new burst recycles the oldest beyond this. */
export const MAX_PARTICLES = 96;
/** Seconds a particle lives. */
export const PARTICLE_LIFE = 0.8;

/** A fixed pool of particles in typed arrays: nothing is allocated after it is made. */
export interface Particles {
  readonly x: Float32Array;
  readonly y: Float32Array;
  readonly vx: Float32Array;
  readonly vy: Float32Array;
  /** 1 as a particle is thrown, falling to 0; a particle at 0 or less is free. */
  readonly life: Float32Array;
  count(): number;
  burst(kind: EffectKind, x: number, y: number, rand?: () => number): void;
  step(seconds: number): void;
}

export function createParticles(_max = MAX_PARTICLES): Particles {
  const empty = new Float32Array(0);
  return { x: empty, y: empty, vx: empty, vy: empty, life: empty, count: () => 0, burst: () => {}, step: () => {} };
}
