// The player while a song plays: the page is marked as singing, for the stylesheet that puts the singing first and the
// controls a singer set beforehand out of the way, and unmarked when the song pauses or ends.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer, manualIntervals, songPayload } from "./player-page.ts";

const player = installPlayer("?id=s1&fakemic=1&singer=Ann");
const { page } = player;
manualTimers();
manualIntervals(); // the fake microphone sings on an interval: held, so the test ends
setGlobal("navigator", {});
setGlobal(
  "fetch",
  fetchStub((url) => {
    if (url === "/songs/s1") return reply(songPayload());
    if (url === "/api/v1/queue") return reply({ version: 1, turns: [] });
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();
const audio = page.el("audio");
const singing = (): boolean => page.document.body.classList.contains("singing");

test("before the song starts the page is not marked as singing", () => {
  assert.equal(singing(), false);
});

test("while the song plays the page is marked as singing", async () => {
  await audio.fire("play");
  assert.equal(singing(), true);
});

test("a pause unmarks it: the controls come back", async () => {
  await audio.fire("pause");
  assert.equal(singing(), false);
});

test("the end of the song unmarks it, for the results", async () => {
  await audio.fire("play");
  await audio.fire("ended");
  await settle();
  assert.equal(singing(), false);
});

test("at the end the results come into view, with Sing again ready for Enter", async () => {
  assert.equal(page.el("results").hidden, false, "the previous test ended the song");
  assert.deepEqual(page.el("results").scrolled, [{ behavior: "smooth", block: "start" }]);
  assert.equal(page.el("again").focused, 1);
});
