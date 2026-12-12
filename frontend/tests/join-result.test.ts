// A turn with two voices ends in one line about them: a duet is one performance (their scores averaged), singers who
// compete get a head-to-head result.
import { test } from "node:test";
import assert from "node:assert/strict";
import { joinedResult } from "../js/join-result.js";

const ann = { name: "Ann", score: 84 };
const bob = { name: "Bob", score: 71 };

test("a duet is one performance: the two scores averaged", () => {
  assert.equal(joinedResult("duet", ann, bob), "Ann & Bob, a duet: 78");
});

test("singers who compete: who won, and by how much", () => {
  assert.equal(joinedResult("compete", ann, bob), "Ann beats Bob, 84 to 71");
  assert.equal(joinedResult("compete", bob, ann), "Ann beats Bob, 84 to 71", "whoever sang first");
  assert.equal(joinedResult("compete", ann, { name: "Bob", score: 84 }), "Ann and Bob tie at 84");
});

test("a second voice that did not say how it joined is just their own score, as the results always showed it", () => {
  assert.equal(joinedResult("", ann, bob), "Bob: 71");
});
