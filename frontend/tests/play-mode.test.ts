// Solo and party: the two modes of the playing page.
import { test } from "node:test";
import assert from "node:assert/strict";
import { partyUrl, playMode, soloUrl } from "../js/play-mode.js";

test("the address says which mode to play in", () => {
  assert.equal(playMode("?mode=party"), "party");
  assert.equal(playMode("?id=s1"), "solo");
  assert.equal(playMode("?mode=solo"), "solo");
});

test("the party screen keeps the rest of the address", () => {
  assert.equal(partyUrl("?mode=party"), "tv.html");
  assert.equal(partyUrl("?mode=party&debug=1&video=off"), "tv.html?debug=1&video=off");
});

test("solo mode opens the song on stage, outside the night's queue", () => {
  assert.equal(soloUrl({ song_id: "s1", singers: ["Ann"] }), "player.html?id=s1&singer=Ann");
  assert.equal(soloUrl({ song_id: "s1", singers: [] }), "player.html?id=s1");
  assert.equal(soloUrl(null), "player.html");
});
