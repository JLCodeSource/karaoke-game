import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { lyricsWorld, rows } from "./fake-lyrics.ts";

const { page } = lyricsWorld({ search: "" });
await import("../js/lyrics-page.js");
await settle(10);

test("opened without a song id it says how to open it", () => {
  assert.equal(page.el("status").textContent, "Open this page from a song (lyrics.html?id=...).");
  assert.deepEqual(rows(page), []);
  assert.equal(page.el("save").disabled, true);
});
