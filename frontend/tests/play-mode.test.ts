// Solo and party: the two modes of the playing page.
import { test } from "node:test";
import assert from "node:assert/strict";
import { partyUrl, playMode } from "../js/play-mode.js";

test("the address says which mode to play in", () => {
  assert.equal(playMode("?mode=party"), "party");
  assert.equal(playMode("?id=s1"), "solo");
  assert.equal(playMode("?mode=solo"), "solo");
});

test("the party screen keeps the rest of the address", () => {
  assert.equal(partyUrl("?mode=party"), "tv.html");
  assert.equal(partyUrl("?mode=party&debug=1&video=off"), "tv.html?debug=1&video=off");
});
