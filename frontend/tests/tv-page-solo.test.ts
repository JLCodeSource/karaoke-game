// The party screen's way out: "Leave party mode" goes to the library, not to a player with no song.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

test("Leave party mode links to the library", () => {
  const html = readFileSync(new URL("../player.html", import.meta.url), "utf8");
  assert.match(html, /<a id="tv-solo" class="btn" href="\.\/">Leave party mode<\/a>/);
});
