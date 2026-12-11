// Stopping the player also stops the microphone it opened (here the pretend singer of ?fakemic).
import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { installSongPlayer, manualIntervals } from "./player-page.ts";

const timers = manualIntervals();
installSongPlayer("?id=s1&fakemic");
const { stopPlayer } = await import("../js/app.js");
await settle();

test("stopping the player stops its microphone", async () => {
  assert.ok(timers.live() > 0, "the pretend singer is running");
  await stopPlayer();
  assert.equal(timers.live(), 0);
});

test("stopping twice is harmless", async () => {
  await stopPlayer();
});
