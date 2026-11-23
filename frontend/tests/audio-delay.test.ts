import { test } from "node:test";
import assert from "node:assert/strict";
import { AUDIO_DELAY_LIMIT, clampAudioDelay, formatAudioDelay, loadAudioDelay, saveAudioDelay, stepAudioDelay } from "../js/audio-delay.js";
import { brokenStorage, memoryStorage } from "./helpers.ts";

test("the delay is clamped to 0..limit and rounded", () => {
  assert.equal(clampAudioDelay(-1), 0);
  assert.equal(clampAudioDelay(99), AUDIO_DELAY_LIMIT);
  assert.equal(clampAudioDelay(0.123), 0.12);
  assert.equal(clampAudioDelay(Number.NaN), 0);
});

test("it is remembered globally, and 0 forgets", () => {
  const storage = memoryStorage();
  assert.equal(loadAudioDelay(storage), 0);
  saveAudioDelay(0.35, storage);
  assert.equal(loadAudioDelay(storage), 0.35);
  saveAudioDelay(0, storage);
  assert.equal(storage.data.size, 0);
});

test("junk or broken storage gives 0", () => {
  assert.equal(loadAudioDelay(memoryStorage({ "karaoke.audioDelay": "abc" })), 0);
  assert.equal(loadAudioDelay(brokenStorage), 0);
  assert.doesNotThrow(() => saveAudioDelay(0.2, brokenStorage));
});

test("formatting", () => {
  assert.equal(formatAudioDelay(0.35), "350 ms");
});

test("stepping moves by one step and stays in range", () => {
  assert.equal(stepAudioDelay(0.1, 1), 0.15);
  assert.equal(stepAudioDelay(0.1, -1), 0.05);
  assert.equal(stepAudioDelay(0, -1), 0);
  assert.equal(stepAudioDelay(AUDIO_DELAY_LIMIT, 1), AUDIO_DELAY_LIMIT);
});
