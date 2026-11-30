import { test } from "node:test";
import assert from "node:assert/strict";
import { NO_STEM_CHOICE, isAudible, isMixing, toggleMute, toggleSolo } from "../js/stem-mixer.js";

test("with nothing chosen every stem is heard and the backing plays whole", () => {
  assert.equal(isMixing(NO_STEM_CHOICE), false);
  assert.equal(isAudible(NO_STEM_CHOICE, "drums"), true);
});

test("muting a stem silences it alone, and muting it again brings it back", () => {
  const muted = toggleMute(NO_STEM_CHOICE, "drums");
  assert.equal(isMixing(muted), true);
  assert.equal(isAudible(muted, "drums"), false);
  assert.equal(isAudible(muted, "bass"), true);
  assert.deepEqual(toggleMute(muted, "drums"), NO_STEM_CHOICE);
});

test("soloing a stem silences every other, and several solos play together", () => {
  const solo = toggleSolo(NO_STEM_CHOICE, "bass");
  assert.equal(isMixing(solo), true);
  assert.equal(isAudible(solo, "bass"), true);
  assert.equal(isAudible(solo, "vocals"), false);
  const two = toggleSolo(solo, "vocals");
  assert.deepEqual([isAudible(two, "bass"), isAudible(two, "vocals"), isAudible(two, "drums")], [true, true, false]);
  assert.deepEqual(toggleSolo(solo, "bass"), NO_STEM_CHOICE);
});

test("a solo wins over a mute: the soloed stem is heard even if it was muted", () => {
  const state = toggleSolo(toggleMute(NO_STEM_CHOICE, "bass"), "bass");
  assert.equal(isAudible(state, "bass"), true);
  assert.equal(isAudible(state, "drums"), false);
});

test("a choice is never changed in place", () => {
  const before = toggleMute(NO_STEM_CHOICE, "drums");
  toggleMute(before, "bass");
  toggleSolo(before, "bass");
  assert.deepEqual(before, { muted: ["drums"], solo: [] });
});
