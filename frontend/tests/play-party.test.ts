// The party screen is the playing page in party mode; tv.html is its old address.
import { test } from "node:test";
import assert from "node:assert/strict";
import { partyAddress, partyScreen } from "../js/play-mode.js";

test("the party screen is party mode, but not the song inside its frame", () => {
  assert.equal(partyScreen("?mode=party"), true);
  assert.equal(partyScreen("?mode=party&results=2"), true);
  assert.equal(partyScreen("?mode=party&tv=1"), false, "the frame's song is the player");
  assert.equal(partyScreen("?id=s1&tv=1"), false);
  assert.equal(partyScreen(""), false);
  assert.equal(partyScreen("?mode=solo"), false);
});

test("tv.html goes to party mode with the query and hash it was opened with", () => {
  assert.equal(partyAddress("", ""), "player.html?mode=party");
  assert.equal(partyAddress("?results=2&video=box", ""), "player.html?mode=party&results=2&video=box");
  assert.equal(partyAddress("?results=2", "#x"), "player.html?mode=party&results=2#x");
  assert.equal(partyAddress("?mode=solo&results=2", ""), "player.html?mode=party&results=2", "tv.html is always party");
});
