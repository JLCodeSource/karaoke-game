// A singer who is no host sees no debugging or host controls.
import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { installSongPlayer } from "./player-page.ts";

const { page } = installSongPlayer("?id=s1");
await import("../js/app.js");
await settle();

test("a singer's player has no song id box and no word timing button", () => {
  assert.equal(page.el("player").hidden, false);
  assert.equal(page.el("song-form").hidden, true);
  assert.equal(page.el("word-timing").hidden, true);
});
