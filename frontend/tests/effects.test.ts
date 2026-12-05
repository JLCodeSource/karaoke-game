import { test } from "node:test";
import assert from "node:assert/strict";
import type { Judgement } from "../js/judgement.js";
import { memoryStorage, storageWith } from "./helpers.ts";
import { BURST_SIZE, MAX_PARTICLES, MILESTONE_EVERY, PARTICLE_LIFE, createParticles, effectFor, effectsActive, loadEffects, loadEffectsSound, loadLowMotion, saveEffects, saveEffectsSound, saveLowMotion } from "../js/effects.js";

test("a Miss gets no effect, even at a milestone number", () => {
  assert.equal(effectFor("miss", 0), "none");
  assert.equal(effectFor("miss", MILESTONE_EVERY), "none");
});

test("Good is small, Great and Perfect are big", () => {
  assert.equal(effectFor("good", 3), "small");
  assert.equal(effectFor("great", 3), "big");
  assert.equal(effectFor("perfect", 3), "big");
});

test("every MILESTONE_EVERY notes in a row is a milestone, for Great or Perfect", () => {
  assert.equal(MILESTONE_EVERY, 10);
  assert.equal(effectFor("perfect", 10), "milestone");
  assert.equal(effectFor("great", 20), "milestone");
  assert.equal(effectFor("perfect", 9), "big");
  assert.equal(effectFor("perfect", 11), "big");
});

test("Good holds the combo, so it never makes a milestone", () => {
  assert.equal(effectFor("good", 10), "small");
});

test("a burst throws as many particles as its effect says, none for none", () => {
  const particles = createParticles();
  particles.burst("none", 10, 10);
  assert.equal(particles.count(), 0);
  particles.burst("small", 10, 10);
  assert.equal(particles.count(), BURST_SIZE.small);
  particles.burst("big", 10, 10);
  assert.equal(particles.count(), BURST_SIZE.small + BURST_SIZE.big);
});

test("the pool is capped: endless bursts never hold more than MAX_PARTICLES, and a new burst still shows", () => {
  const particles = createParticles();
  for (let i = 0; i < 20; i++) particles.burst("milestone", 10, 10);
  assert.equal(particles.count(), MAX_PARTICLES);
  assert.equal(particles.life.length, MAX_PARTICLES);
  particles.burst("small", 99, 99, () => 0.5);
  assert.equal(particles.count(), MAX_PARTICLES);
  assert.ok(particles.x.includes(99), "the newest burst replaced the oldest particles");
});

test("a milestone burst fits in the cap with room to spare", () => {
  assert.ok(BURST_SIZE.milestone * 2 <= MAX_PARTICLES);
});

test("particles move and fade as time steps, and are gone after their life", () => {
  const particles = createParticles();
  particles.burst("big", 50, 50, () => 1);
  const before = { x: particles.x[0], y: particles.y[0] };
  particles.step(PARTICLE_LIFE / 2);
  assert.ok(Math.abs(particles.life[0]! - 0.5) < 1e-6);
  assert.ok(particles.x[0] !== before.x || particles.y[0] !== before.y, "it moved");
  assert.equal(particles.count(), BURST_SIZE.big);
  particles.step(PARTICLE_LIFE / 2 + 0.01);
  assert.equal(particles.count(), 0);
});

const blocked = (): never => {
  throw new Error("blocked");
};
const broken = storageWith({ getItem: blocked, setItem: blocked });

test("effects are on by default and the player's choice is remembered", () => {
  const storage = memoryStorage();
  assert.equal(loadEffects(storage), true);
  saveEffects(false, storage);
  assert.equal(loadEffects(storage), false);
  saveEffects(true, storage);
  assert.equal(loadEffects(storage), true);
});

test("the milestone sounds are off by default and the choice is remembered", () => {
  const storage = memoryStorage();
  assert.equal(loadEffectsSound(storage), false);
  saveEffectsSound(true, storage);
  assert.equal(loadEffectsSound(storage), true);
  saveEffectsSound(false, storage);
  assert.equal(loadEffectsSound(storage), false);
});

test("low motion is off by default and the choice is remembered", () => {
  const storage = memoryStorage();
  assert.equal(loadLowMotion(storage), false);
  saveLowMotion(true, storage);
  assert.equal(loadLowMotion(storage), true);
  assert.equal(loadLowMotion(memoryStorage()), false, "kept per browser");
  saveLowMotion(false, storage);
  assert.equal(loadLowMotion(storage), false);
  assert.equal(loadLowMotion(undefined), false);
  assert.doesNotThrow(() => saveLowMotion(true, broken));
});

test("settings fall back to their defaults when storage is missing or blocked", () => {
  for (const storage of [undefined, broken]) {
    assert.equal(loadEffects(storage), true);
    assert.equal(loadEffectsSound(storage), false);
    saveEffects(false, storage);
    saveEffectsSound(true, storage);
  }
});

test("reduced motion turns effects off whatever the setting says", () => {
  assert.equal(effectsActive(true, false), true);
  assert.equal(effectsActive(false, false), false);
  assert.equal(effectsActive(true, true), false);
  assert.equal(effectsActive(false, true), false);
});

import { CHIME_BASE_HZ, CHIME_RATIOS, CHIME_RING, chimeNotes, playChime, type ChimeContext } from "../js/effects.js";

test("the chime rises from the base note, one more note per milestone up to every ratio", () => {
  const at10 = chimeNotes(MILESTONE_EVERY);
  assert.equal(at10.length, 3);
  assert.equal(at10[0], CHIME_BASE_HZ);
  assert.deepEqual(at10, [...at10].sort((a, b) => a - b));
  assert.equal(chimeNotes(MILESTONE_EVERY * 2).length, 4);
  assert.deepEqual(chimeNotes(MILESTONE_EVERY * 50), CHIME_RATIOS.map((r) => CHIME_BASE_HZ * r));
});

test("playChime schedules one quiet, fading oscillator per note, all into the output", () => {
  const log: string[] = [];
  const starts: number[] = [];
  const audio: ChimeContext = {
    currentTime: 5,
    destination: { name: "out" },
    createOscillator: () => ({
      type: "",
      frequency: { value: 0 },
      connect: () => void log.push("osc-connect"),
      start: (when) => void starts.push(when),
      stop: (when) => void log.push(`stop ${when > 5 ? "later" : "now"}`),
    }),
    createGain: () => ({
      gain: { setValueAtTime: () => void log.push("gain-set"), exponentialRampToValueAtTime: () => void log.push("gain-fade") },
      connect: (node) => void log.push(`gain-connect ${(node as { name?: string }).name ?? "?"}`),
    }),
  };
  playChime(audio, MILESTONE_EVERY);
  assert.equal(starts.length, 3);
  assert.equal(starts[0], 5);
  assert.ok(starts[1]! > starts[0]!);
  assert.equal(log.filter((l) => l === "gain-fade").length, 3);
  assert.equal(log.filter((l) => l === "gain-connect out").length, 3);
  assert.ok(CHIME_RING > 0);
  playChime(undefined, MILESTONE_EVERY); // no audio support: nothing happens
});

import { createEffects, type EffectsOptions } from "../js/effects.js";

/** A rig over a recording canvas; `set` changes what the page would report. */
function rig(over: Partial<EffectsOptions> = {}) {
  const calls: string[] = [];
  const fills: unknown[] = [];
  const sizes: number[] = [];
  let style: unknown = "";
  const ctx = {
    get fillStyle() { return style as string; },
    set fillStyle(v) { style = v; fills.push(v); },
    globalAlpha: 1,
    clearRect: () => void calls.push("clear"),
    fillRect: (_x: number, _y: number, w: number) => void (calls.push("fill"), sizes.push(w)),
  };
  const chimes: number[] = [];
  const audio = { currentTime: 0, destination: {}, createOscillator: () => { chimes.push(1); return { type: "", frequency: { value: 0 }, connect: () => {}, start: () => {}, stop: () => {} }; }, createGain: () => ({ gain: { setValueAtTime: () => {}, exponentialRampToValueAtTime: () => {} }, connect: () => {} }) };
  const effects = createEffects({ ctx, size: () => ({ width: 400, height: 200 }), wanted: () => true, reducedMotion: () => false, sound: () => false, audio: () => audio, scale: 1, ...over });
  return { effects, calls, fills, sizes, chimes, count: (what: string) => calls.filter((c) => c === what).length };
}

test("a judgement bursts onto the canvas, one rect per particle", () => {
  const { effects, count } = rig();
  effects.judged("great", 3);
  effects.frame(0.016);
  assert.equal(count("fill"), BURST_SIZE.big);
});

test("a Miss, the setting off, or reduced motion draws nothing", () => {
  const cases: [Judgement, Partial<EffectsOptions>][] = [
    ["miss", {}],
    ["perfect", { wanted: () => false }],
    ["perfect", { reducedMotion: () => true }],
  ];
  for (const [judgement, options] of cases) {
    const { effects, calls } = rig(options);
    effects.judged(judgement, 5);
    effects.frame(0.016);
    assert.deepEqual(calls, []);
  }
});

test("once every particle has faded the canvas is cleared one last time, then frames cost nothing", () => {
  const { effects, calls, count } = rig();
  effects.judged("good", 1);
  effects.frame(PARTICLE_LIFE + 0.1);
  assert.equal(count("fill"), 0);
  assert.equal(count("clear"), 1);
  const before = calls.length;
  effects.frame(0.016);
  effects.frame(0.016);
  assert.equal(calls.length, before);
});

test("a milestone is drawn in its own colour and chimes only when the sound is on", () => {
  const quiet = rig();
  quiet.effects.judged("perfect", MILESTONE_EVERY);
  quiet.effects.frame(0.016);
  assert.equal(quiet.chimes.length, 0);
  const loud = rig({ sound: () => true });
  loud.effects.judged("perfect", MILESTONE_EVERY);
  loud.effects.judged("perfect", MILESTONE_EVERY + 1);
  loud.effects.frame(0.016);
  assert.equal(loud.chimes.length, chimeNotes(MILESTONE_EVERY).length, "only the milestone chimes");
  assert.equal(new Set(loud.fills).size, 2, "a big burst and a milestone burst use two colours");
});

test("the TV scale makes the particles bigger, and reset clears the screen", () => {
  const sizeAt = (scale: number): number => {
    const { effects, sizes } = rig({ scale });
    effects.judged("perfect", 1);
    effects.frame(0.016);
    return Math.max(...sizes);
  };
  assert.ok(sizeAt(2) > sizeAt(1));
  const { effects, count } = rig();
  effects.judged("perfect", 1);
  effects.reset();
  effects.frame(0.016);
  assert.equal(count("fill"), 0);
});
