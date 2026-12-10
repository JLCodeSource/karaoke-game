// The lyrics page for anyone who is not a signed-in host: the lines, read-only, and where to sign in.
import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { lyricsWorld, rows, timeOf, wordsOf } from "./fake-lyrics.ts";

const edited = [{ text: "A host's line", start: 2, duration: 1 }];
const { page, changes } = lyricsWorld({ host: false, edited });
await import("../js/lyrics-page.js");
await settle(10);

test("a player who is not a host sees the lines but cannot change or save them", () => {
  assert.deepEqual(
    rows(page).map((row) => [wordsOf(row).value, wordsOf(row).disabled, timeOf(row).disabled]),
    [["A host's line", true, true]],
  );
  assert.equal(page.el("save").disabled, true);
  assert.equal(page.el("revert").hidden, true);
  assert.equal(page.el("export").hidden, true, "the export is a host's");
  assert.equal(page.el("status").textContent, "Only a host can change the lyrics: sign in as a host on the Account page.");
  assert.deepEqual(changes, []);
});
