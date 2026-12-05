// Each frame touches the page only where something changed: over a remote desktop every rewritten box is sent again,
// even when it shows the same text.
import { test } from "node:test";
import assert from "node:assert/strict";
import { FakeElement, manualTimers, settle } from "./fake-dom.ts";
import { installSongPlayer, manualIntervals } from "./player-page.ts";

const player = installSongPlayer("?id=s1&fakemic=1&singer=Ann");
const { page } = player;
manualIntervals(); // the pretend singer stays quiet: no samples, so the score holds still
manualTimers();
await import("../js/app.js");
await settle();
const audio = page.el("audio");

/** Count every write to an element's text from here on. */
function countWrites(el: FakeElement): () => number {
  let writes = 0;
  const own = Object.getOwnPropertyDescriptor(FakeElement.prototype, "textContent")!;
  Object.defineProperty(el, "textContent", {
    get: () => own.get!.call(el),
    set: (value: string) => {
      writes++;
      own.set!.call(el, value);
    },
  });
  return () => writes;
}

test("frames that change nothing on screen leave the time and the score alone", async () => {
  await page.el("play").fire("click");
  await audio.fire("play");
  const timeWrites = countWrites(page.el("time"));
  const scoreWrites = countWrites(page.el("score"));
  for (const t of [1.21, 1.22, 1.23, 1.24]) {
    audio.currentTime = t;
    player.frame();
  }
  assert.equal(page.el("time").textContent, "1.2s");
  assert.equal(timeWrites(), 1, "the time is written once, when it first reads 1.2 s");
  assert.equal(page.el("score").textContent, "0");
  assert.equal(scoreWrites(), 0, "the score already shows 0, so it is not written again");
  audio.currentTime = 1.31;
  player.frame();
  assert.equal(page.el("time").textContent, "1.3s");
  assert.equal(timeWrites(), 2, "a new tenth of a second is written");
});
