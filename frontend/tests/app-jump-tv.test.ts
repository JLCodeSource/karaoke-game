// A run that jumped on the TV's frame (a keyboard at the TV): the TV page hears the song end with no result to keep.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, settle } from "./fake-dom.ts";
import { installSongPlayer, manualIntervals, singThrough } from "./player-page.ts";

const player = installSongPlayer("?id=s1&fakemic=1&tv=1");
const { page } = player;
const sent: { type: string; details?: object }[] = [];
(globalThis as unknown as { window: { parent: object } }).window.parent = { postMessage: (m: { type: string }) => void sent.push(m) };
manualTimers();
const singer = manualIntervals();
await import("../js/app.js");
await settle();
const audio = page.el("audio");

test("the TV is told the song ended, with nothing to keep", async () => {
  audio.currentTime = 0;
  await page.el("forward").fire("click");
  await singThrough(audio, () => singer.tick());
  await settle();
  const ended = sent.filter((m) => m.type === "ended").at(-1);
  assert.ok(ended, "the TV hears the end");
  assert.equal(ended.details, undefined);
});
