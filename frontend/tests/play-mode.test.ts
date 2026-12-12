// Solo and party: the two modes of the playing page.
import { test } from "node:test";
import assert from "node:assert/strict";
import { playMode } from "../js/play-mode.js";

test("the address says which mode to play in", () => {
  assert.equal(playMode("?mode=party"), "party");
  assert.equal(playMode("?id=s1"), "solo");
  assert.equal(playMode("?mode=solo"), "solo");
});
