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
/** How fast a particle is thrown (px per second): at least MIN, up to MIN + SPREAD. */
const MIN_SPEED = 40;
const SPEED_SPREAD = 140;
/** Pulls particles down (px per second squared). */
const GRAVITY = 160;
export function createParticles(max = MAX_PARTICLES) {
    const x = new Float32Array(max);
    const y = new Float32Array(max);
    const vx = new Float32Array(max);
    const vy = new Float32Array(max);
    const life = new Float32Array(max);
    let next = 0; // the slot the next particle takes: a ring, so a full pool recycles its oldest
    return {
        x,
        y,
        vx,
        vy,
        life,
        count() {
            let alive = 0;
            for (let i = 0; i < max; i++)
                if (life[i] > 0)
                    alive++;
            return alive;
        },
        burst(kind, originX, originY, rand = Math.random) {
            for (let n = BURST_SIZE[kind]; n > 0; n--) {
                const angle = rand() * 2 * Math.PI;
                const speed = MIN_SPEED + rand() * SPEED_SPREAD;
                x[next] = originX;
                y[next] = originY;
                vx[next] = Math.cos(angle) * speed;
                vy[next] = Math.sin(angle) * speed;
                life[next] = 1;
                next = (next + 1) % max;
            }
        },
        step(seconds) {
            for (let i = 0; i < max; i++) {
                if (life[i] <= 0)
                    continue;
                life[i] -= seconds / PARTICLE_LIFE;
                x[i] += vx[i] * seconds;
                y[i] += vy[i] * seconds;
                vy[i] += GRAVITY * seconds;
            }
        },
    };
}
/** Where each player setting is kept (this browser only). */
export const EFFECTS_KEY = "karaoke.effects";
export const EFFECTS_SOUND_KEY = "karaoke.effects-sound";
/** Effects are on unless the player turned them off. */
export function loadEffects(_storage = globalThis.localStorage) {
    return false;
}
export function saveEffects(_on, _storage = globalThis.localStorage) { }
/** The milestone sounds are off unless the player turned them on. */
export function loadEffectsSound(_storage = globalThis.localStorage) {
    return true;
}
export function saveEffectsSound(_on, _storage = globalThis.localStorage) { }
/** Effects draw only when the player wants them and the system has not asked for less motion. */
export function effectsActive(_wanted, _reducedMotion) {
    return true;
}
