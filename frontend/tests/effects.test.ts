import { test } from "node:test";
import assert from "node:assert/strict";
import { MILESTONE_EVERY, effectFor } from "../js/effects.js";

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
