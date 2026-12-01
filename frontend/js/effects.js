// Hit effects (pure rules first: no DOM). Which effect a judgement earns, given the combo it leaves behind.
/** A milestone every this many notes in a row. */
export const MILESTONE_EVERY = 10;
/** The effect for a judgement; `combo` is the combo after that note. Only a note that grew the combo can hit a milestone. */
export function effectFor(judgement, combo) {
    if (judgement === "miss")
        return "none";
    if (judgement === "good")
        return "small"; // Good holds the combo, so it never reaches a new milestone
    return combo > 0 && combo % MILESTONE_EVERY === 0 ? "milestone" : "big";
}
/** Particles a burst throws, by effect. */
export const BURST_SIZE = { none: 0, small: 6, big: 14, milestone: 36 };
/** The most particles alive at once: a new burst recycles the oldest beyond this. */
export const MAX_PARTICLES = 96;
/** Seconds a particle lives. */
export const PARTICLE_LIFE = 0.8;
export function createParticles(_max = MAX_PARTICLES) {
    const empty = new Float32Array(0);
    return { x: empty, y: empty, vx: empty, vy: empty, life: empty, count: () => 0, burst: () => { }, step: () => { } };
}
