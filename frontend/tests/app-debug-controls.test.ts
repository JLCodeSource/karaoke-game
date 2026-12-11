// The debugging controls come back with ?debug.
import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { installSongPlayer } from "./player-page.ts";

const { page } = installSongPlayer("?id=s1&debug=1");
await import("../js/app.js");
await settle();

test("?debug shows the song id box and the word timing button", () => {
  assert.equal(page.el("song-form").hidden, false);
  assert.equal(page.el("word-timing").hidden, false);
});
