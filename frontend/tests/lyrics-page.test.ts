// The lyrics page for a signed-in host: fix a line's words or time, save, and go back to the song's own lines.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { settle } from "./fake-dom.ts";
import { LYRICS_IDS, ORIGINAL, lyricsWorld, rows, timeOf, wordsOf } from "./fake-lyrics.ts";
import { missingIds } from "./helpers.ts";

const { page, changes, saveStatus, revertStatus } = lyricsWorld();
await import("../js/lyrics-page.js");
await settle(10);

test("lyrics.html has every element the page uses", () => {
  assert.deepEqual(missingIds(readFileSync(new URL("../lyrics.html", import.meta.url), "utf8"), LYRICS_IDS), []);
});

test("the song's lines load into one row each, with their time and words", () => {
  assert.equal(page.el("title").textContent, "Solo - Nobody");
  assert.equal(page.el("back").href, "player.html?id=s");
  assert.deepEqual(
    rows(page).map((row) => [timeOf(row).value, wordsOf(row).value, wordsOf(row).disabled]),
    [
      ["1", "La la lah", false],
      ["3.5", "Second line", false],
    ],
  );
  assert.equal(page.el("save").disabled, false);
  assert.equal(page.el("revert").hidden, true, "nothing to revert yet");
});

test("a host gets a link to download the song as an UltraStar zip", () => {
  assert.equal(page.el("export").href, "/api/v1/songs/s/ultrastar");
  assert.equal(page.el("export").hidden, false);
});

test("a host saves the corrected words and times, trimmed, on the session", async () => {
  wordsOf(rows(page)[0]).value = "  La la la ";
  timeOf(rows(page)[1]).value = "4";
  await page.el("save").fire("click");
  await settle(10);
  assert.deepEqual(changes.at(-1), [
    "PUT",
    { lines: [{ text: "La la la", start: 1, duration: 2 }, { text: "Second line", start: 4, duration: 2 }] },
  ]);
  assert.equal(page.el("status").textContent, "Saved: the player now shows these lines.");
  assert.equal(page.el("revert").hidden, false);
});

test("a line whose words are cleared is left out", async () => {
  wordsOf(rows(page)[1]).value = " ";
  await page.el("save").fire("click");
  await settle(10);
  assert.deepEqual(changes.at(-1), ["PUT", { lines: [{ text: "La la la", start: 1, duration: 2 }] }]);
});

test("a line with no usable time is not sent", async () => {
  const sent = changes.length;
  wordsOf(rows(page)[1]).value = "Second line";
  for (const bad of ["", "-1", "soon"]) {
    timeOf(rows(page)[1]).value = bad;
    await page.el("save").fire("click");
    await settle(10);
    assert.equal(page.el("status").textContent, "Line 2 needs a time in seconds, 0 or more.");
  }
  assert.equal(changes.length, sent);
  timeOf(rows(page)[1]).value = "3.5";
});

test("a refused save says why", async () => {
  for (const [status, said] of [
    [401, "Sign in again as a host to save."],
    [422, "The server refused these lines: a line may be at most 300 characters and 60 seconds long."],
    [500, "Could not save (500)."],
  ] as const) {
    saveStatus.value = status;
    await page.el("save").fire("click");
    await settle(10);
    assert.equal(page.el("status").textContent, said);
  }
  saveStatus.value = 200;
});

test("a refused revert says why and keeps the corrected lines on the page", async () => {
  for (const [status, said] of [
    [401, "Sign in again as a host to revert."],
    [500, "Could not revert (500)."],
  ] as const) {
    revertStatus.value = status;
    await page.el("revert").fire("click");
    await settle(10);
    assert.equal(page.el("status").textContent, said);
    assert.equal(wordsOf(rows(page)[0]).value.trim(), "La la la", "the words the host typed stay as typed");
    assert.equal(page.el("revert").hidden, false);
  }
  revertStatus.value = 204;
});

test("reverting goes back to the song's own lines", async () => {
  await page.el("revert").fire("click");
  await settle(10);
  assert.equal(changes.at(-1)?.[0], "DELETE");
  assert.deepEqual(
    rows(page).map((row) => [timeOf(row).value, wordsOf(row).value]),
    ORIGINAL.map((line) => [String(line.start), line.text]),
  );
  assert.equal(page.el("status").textContent, "Back to the song's own lyrics.");
  assert.equal(page.el("revert").hidden, true);
});
