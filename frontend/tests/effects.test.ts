import { test } from "node:test";
import assert from "node:assert/strict";
import { BURST_SIZE, MAX_PARTICLES, MILESTONE_EVERY, PARTICLE_LIFE, createParticles, effectFor, effectsActive, loadEffects, loadEffectsSound, saveEffects, saveEffectsSound } from "../js/effects.js";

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

const store = (): Storage => {
  const data = new Map<string, string>();
  return { getItem: (k: string) => data.get(k) ?? null, setItem: (k: string, v: string) => void data.set(k, v), removeItem: (k: string) => void data.delete(k) } as Storage;
};
const broken = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("blocked"); }, removeItem: () => {} } as unknown as Storage;

test("effects are on by default and the player's choice is remembered", () => {
  const storage = store();
  assert.equal(loadEffects(storage), true);
  saveEffects(false, storage);
  assert.equal(loadEffects(storage), false);
  saveEffects(true, storage);
  assert.equal(loadEffects(storage), true);
});

test("the milestone sounds are off by default and the choice is remembered", () => {
  const storage = store();
  assert.equal(loadEffectsSound(storage), false);
  saveEffectsSound(true, storage);
  assert.equal(loadEffectsSound(storage), true);
  saveEffectsSound(false, storage);
  assert.equal(loadEffectsSound(storage), false);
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
