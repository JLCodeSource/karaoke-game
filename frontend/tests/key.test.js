import { test } from "node:test";
import assert from "node:assert/strict";
import { MAX_SHIFT, applyShift, clampShift, describeShift, loadKey, saveKey } from "../js/key.js";

function memoryStorage() {
  const data = new Map();
  return { getItem: (k) => (data.has(k) ? data.get(k) : null), setItem: (k, v) => data.set(k, v), data };
}

test("shifts are whole semitones within range", () => {
  assert.equal(clampShift(2.4), 2);
  assert.equal(clampShift(-99), -MAX_SHIFT);
  assert.equal(clampShift(99), MAX_SHIFT);
  assert.equal(clampShift("junk"), 0);
  assert.equal(clampShift(-0), 0);
});

test("describing a shift", () => {
  assert.equal(describeShift(0), "Original key");
  assert.equal(describeShift(2), "+2");
  assert.equal(describeShift(-3), "−3");
});

test("the note targets move with the key and come back exactly", () => {
  const notes = [{ pitch: 60, start: 0, duration: 1 }, { pitch: 67.5, start: 1, duration: 1 }];
  const original = applyShift(notes, 3);
  assert.deepEqual(notes.map((n) => n.pitch), [63, 70.5]);
  applyShift(notes, -2, original);
  assert.deepEqual(notes.map((n) => n.pitch), [58, 65.5]);
  applyShift(notes, 0, original);
  assert.deepEqual(notes.map((n) => n.pitch), [60, 67.5]);
});

test("the key is remembered per song; junk and broken storage give the original key", () => {
  const s = memoryStorage();
  saveKey("song-a", -2, s);
  saveKey("song-b", 9, s);
  assert.equal(loadKey("song-a", s), -2);
  assert.equal(loadKey("song-b", s), MAX_SHIFT);
  assert.equal(loadKey("song-c", s), 0);
  saveKey("song-a", 0, s);
  assert.ok(!JSON.parse(s.data.get("songKeys")).hasOwnProperty("song-a"), "the original key is not stored");
  s.data.set("songKeys", "nope");
  assert.equal(loadKey("song-b", s), 0);
  assert.equal(loadKey("x", { getItem() { throw new Error("no"); } }), 0);
});
