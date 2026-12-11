// On the TV a second singer, handed over by the TV page, is drawn and scored beside the first.
import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { FakeWorkletNode } from "./fake-audio.ts";
import { fakeStream } from "./fake-rtc.ts";
import { installTvPlayer } from "./player-page.ts";
import { pushSecondSinger } from "../js/tv-bridge.js";

const player = installTvPlayer();
const { page } = player;
await import("../js/app.js");
await settle();
const frame = (globalThis as unknown as { window: object }).window;
const audio = page.el("audio");

/** The second singer's phone reports the melody as the song goes by. */
async function sing(): Promise<void> {
  await audio.fire("play");
  for (let t = 1; t < 7.5; t += 0.05) {
    audio.currentTime = t;
    FakeWorkletNode.pitch.hear([60, 64, 67, 72, 62, 65][Math.floor(t - 1)] ?? null);
    player.frame();
  }
}

test("their score shows while they sing, and in the results", async () => {
  assert.equal(pushSecondSinger(frame, { name: "Bo", audio: fakeStream(["audio"]) as unknown as MediaStream, delay: 0 }), true);
  await settle();
  await sing();
  assert.equal(page.el("second-score").hidden, false);
  assert.match(page.el("second-score").textContent, /^Bo \d+$/);
  assert.ok(player.canvasCalls.includes("stroke"), "their line is on the roll");
  audio.paused = true;
  await audio.fire("ended");
  assert.equal(page.el("results").hidden, false);
  assert.match(page.el("second-result").textContent, /^Bo: [1-9]\d*$/);
});

test("with the second singer gone, their score goes too", async () => {
  pushSecondSinger(frame, null);
  await settle();
  player.frame();
  await audio.fire("play");
  player.frame();
  assert.equal(page.el("second-score").hidden, true);
});
