// The player can be stopped: it lets go of what it holds on the page, so a second song can start in the same page.
import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { installSongPlayer } from "./player-page.ts";

const player = installSongPlayer("?id=s1");
const { page, windowHandlers, frames } = player;
const { stopPlayer } = await import("../js/app.js");
await settle();

test("stopping the player takes its listeners off the window and the audio", async () => {
  assert.equal(windowHandlers["keydown"]?.length, 1, "the player is listening for the arrow keys");
  assert.equal(windowHandlers["resize"]?.length, 1, "and for the window's size");
  const audio = page.el("audio");
  assert.ok(audio.listenerCount("play") > 0, "and for the song's audio");
  await stopPlayer();
  assert.deepEqual(windowHandlers["keydown"], []);
  assert.deepEqual(windowHandlers["resize"], []);
  for (const type of ["play", "pause", "ended", "seeked"]) assert.equal(audio.listenerCount(type), 0, `the audio's ${type} listeners`);
});

test("stopping the player ends its frame loop", async () => {
  await page.el("audio").fire("play");
  assert.ok(frames.length > 0, "playing draws frames");
  await stopPlayer();
  player.frame();
  assert.deepEqual(frames, [], "no frame asks for another");
});
