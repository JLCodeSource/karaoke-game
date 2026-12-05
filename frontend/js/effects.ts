// Hit effects (pure rules first: no DOM). Which effect a judgement earns, given the combo it leaves behind.

import type { Judgement } from "./judgement.js";
import { DEFAULTS } from "./roll.js";
import { readText, writeText } from "./number-storage.js";
import type { KeyValueStorage } from "./types.js";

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

/** Every effect, smallest first: a particle remembers its effect as an index into this. */
const KINDS: readonly EffectKind[] = ["none", "small", "big", "milestone"];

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
  /** Index into KINDS of the effect that threw each particle, for its colour. */
  readonly tint: Uint8Array;
  count(): number;
  /** `scale` makes the particles fly faster, for a bigger screen. */
  burst(kind: EffectKind, x: number, y: number, rand?: () => number, scale?: number): void;
  step(seconds: number): void;
}

/** How fast a particle is thrown (px per second): at least MIN, up to MIN + SPREAD. */
const MIN_SPEED = 40;
const SPEED_SPREAD = 140;
/** Pulls particles down (px per second squared). */
const GRAVITY = 160;

export function createParticles(max = MAX_PARTICLES): Particles {
  const x = new Float32Array(max);
  const y = new Float32Array(max);
  const vx = new Float32Array(max);
  const vy = new Float32Array(max);
  const life = new Float32Array(max);
  const tint = new Uint8Array(max);
  let next = 0; // the slot the next particle takes: a ring, so a full pool recycles its oldest
  return {
    x,
    y,
    vx,
    vy,
    life,
    tint,
    count() {
      let alive = 0;
      for (let i = 0; i < max; i++) if (life[i]! > 0) alive++;
      return alive;
    },
    burst(kind, originX, originY, rand = Math.random, scale = 1) {
      const tintOf = KINDS.indexOf(kind);
      for (let n = BURST_SIZE[kind]; n > 0; n--) {
        const angle = rand() * 2 * Math.PI;
        const speed = (MIN_SPEED + rand() * SPEED_SPREAD) * scale;
        x[next] = originX;
        y[next] = originY;
        vx[next] = Math.cos(angle) * speed;
        vy[next] = Math.sin(angle) * speed;
        life[next] = 1;
        tint[next] = tintOf;
        next = (next + 1) % max;
      }
    },
    step(seconds) {
      for (let i = 0; i < max; i++) {
        if (life[i]! <= 0) continue;
        life[i]! -= seconds / PARTICLE_LIFE;
        x[i]! += vx[i]! * seconds;
        y[i]! += vy[i]! * seconds;
        vy[i]! += GRAVITY * seconds;
      }
    },
  };
}

/** Where each player setting is kept (this browser only). */
const EFFECTS_KEY = "karaoke.effects";
const EFFECTS_SOUND_KEY = "karaoke.effects-sound";

/** A yes/no kept as "1" or "0"; storage that is missing or blocked just means the default. */
function readFlag(key: string, fallback: boolean, storage: KeyValueStorage | undefined): boolean {
  const raw = readText(key, storage);
  return raw == null ? fallback : raw === "1";
}
const writeFlag = (key: string, on: boolean, storage: KeyValueStorage | undefined): void => writeText(key, on ? "1" : "0", storage);

/** Effects are on unless the player turned them off. */
export const loadEffects = (storage: KeyValueStorage | undefined = globalThis.localStorage): boolean => readFlag(EFFECTS_KEY, true, storage);
export const saveEffects = (on: boolean, storage: KeyValueStorage | undefined = globalThis.localStorage): void => writeFlag(EFFECTS_KEY, on, storage);
/** The milestone sounds are off unless the player turned them on. */
export const loadEffectsSound = (storage: KeyValueStorage | undefined = globalThis.localStorage): boolean => readFlag(EFFECTS_SOUND_KEY, false, storage);
export const saveEffectsSound = (on: boolean, storage: KeyValueStorage | undefined = globalThis.localStorage): void => writeFlag(EFFECTS_SOUND_KEY, on, storage);

/** Low motion: the player's own setting for fewer, larger steps (a slow link such as a remote desktop). */
const LOW_MOTION_KEY = "karaoke.low-motion";
export const loadLowMotion = (storage: KeyValueStorage | undefined = globalThis.localStorage): boolean => readFlag(LOW_MOTION_KEY, false, storage);
export const saveLowMotion = (on: boolean, storage: KeyValueStorage | undefined = globalThis.localStorage): void => writeFlag(LOW_MOTION_KEY, on, storage);

/** The system-wide request for less motion (a page setting of the operating system or browser). */
const REDUCED_MOTION_QUERY = "(prefers-reduced-motion: reduce)";
export function prefersReducedMotion(win: { matchMedia?: (query: string) => { matches: boolean } } | undefined = globalThis.window): boolean {
  return win?.matchMedia?.(REDUCED_MOTION_QUERY).matches ?? false;
}

/** Effects draw only when the player wants them and the system has not asked for less motion. */
export const effectsActive = (wanted: boolean, reducedMotion: boolean): boolean => wanted && !reducedMotion;

/** The lowest note of a milestone chime (Hz), and the ratios of the notes above it: a rising major arpeggio. */
export const CHIME_BASE_HZ = 523.25;
export const CHIME_RATIOS: readonly number[] = [1, 5 / 4, 3 / 2, 2, 5 / 2];
/** Seconds between chime notes, and how long each rings. */
const CHIME_GAP = 0.07;
export const CHIME_RING = 0.25;
/** How loud each note starts (0-1): quiet, under the singer's own voice. */
const CHIME_GAIN = 0.12;

/** The pitches (Hz) of the chime for a milestone: more notes the longer the combo, up to all CHIME_RATIOS. */
export function chimeNotes(combo: number): number[] {
  const count = Math.min(CHIME_RATIOS.length, 2 + Math.floor(combo / MILESTONE_EVERY));
  return CHIME_RATIOS.slice(0, count).map((ratio) => CHIME_BASE_HZ * ratio);
}

/** The slice of an AudioContext the chime uses. */
export interface ChimeContext {
  readonly currentTime: number;
  readonly destination: object;
  createOscillator(): {
    type: string;
    frequency: { value: number };
    connect(node: object): unknown;
    start(when: number): void;
    stop(when: number): void;
  };
  createGain(): {
    gain: { setValueAtTime(value: number, when: number): unknown; exponentialRampToValueAtTime(value: number, when: number): unknown };
    connect(node: object): unknown;
  };
}

/** Play the milestone chime, synthesised: no audio files. */
export function playChime(audio: ChimeContext | undefined, combo: number): void {
  if (!audio) return;
  chimeNotes(combo).forEach((hz, i) => {
    const start = audio.currentTime + i * CHIME_GAP;
    const osc = audio.createOscillator();
    const gain = audio.createGain();
    osc.type = "sine";
    osc.frequency.value = hz;
    gain.gain.setValueAtTime(CHIME_GAIN, start);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + CHIME_RING); // fade out, so there is no click
    osc.connect(gain);
    gain.connect(audio.destination);
    osc.start(start);
    osc.stop(start + CHIME_RING);
  });
}

/** The slice of a 2D canvas context the effects draw with. */
export interface DrawContext {
  fillStyle: string | CanvasGradient | CanvasPattern;
  globalAlpha: number;
  clearRect(x: number, y: number, w: number, h: number): void;
  fillRect(x: number, y: number, w: number, h: number): void;
}

export interface EffectsOptions {
  /** Where to draw; null when the page has no effects canvas. */
  ctx: DrawContext | null;
  /** The canvas size in CSS pixels. */
  size(): { width: number; height: number };
  /** The player's setting, the system's reduced-motion request, the sound setting and the audio output: read when an effect fires. */
  wanted(): boolean;
  reducedMotion(): boolean;
  sound(): boolean;
  audio(): ChimeContext | undefined;
  /** 1 on a laptop; larger on the TV. */
  scale: number;
}

export interface EffectsRig {
  /** A note ended with this judgement, leaving this combo. */
  judged(judgement: Judgement, combo: number): void;
  /** Advance and draw; costs nothing while nothing is on screen. */
  frame(seconds: number): void;
  /** Forget everything on screen. */
  reset(): void;
}

/** What each effect's particles are painted. */
const TINTS: Readonly<Record<EffectKind, string>> = { none: "#ffffff", small: "#60a5fa", big: "#34d399", milestone: "#fbbf24" };
/** The side of a particle in CSS pixels at scale 1. */
export const PARTICLE_SIZE = 4;

export function createEffects({ ctx, size, wanted, reducedMotion, sound, audio, scale }: EffectsOptions): EffectsRig {
  const particles = createParticles();
  let dirty = false; // something is on the canvas that has to be moved or wiped
  return {
    judged(judgement, combo) {
      if (!ctx || !effectsActive(wanted(), reducedMotion())) return;
      const kind = effectFor(judgement, combo);
      if (kind === "none") return;
      const { width, height } = size();
      particles.burst(kind, width * DEFAULTS.playheadFrac, height / 2, Math.random, scale);
      dirty = true;
      if (kind === "milestone" && sound()) playChime(audio(), combo);
    },
    frame(seconds) {
      if (!ctx || !dirty) return;
      const { width, height } = size();
      particles.step(seconds);
      ctx.clearRect(0, 0, width, height);
      let alive = false;
      let painted = -1;
      const side = PARTICLE_SIZE * scale;
      for (let i = 0; i < particles.life.length; i++) {
        const life = particles.life[i]!;
        if (life <= 0) continue;
        alive = true;
        const tint = particles.tint[i]!;
        if (tint !== painted) ctx.fillStyle = TINTS[KINDS[(painted = tint)]!];
        ctx.globalAlpha = life;
        ctx.fillRect(particles.x[i]! - side / 2, particles.y[i]! - side / 2, side, side);
      }
      ctx.globalAlpha = 1;
      dirty = alive;
    },
    reset() {
      particles.life.fill(0);
      if (dirty) ctx?.clearRect(0, 0, size().width, size().height);
      dirty = false;
    },
  };
}
