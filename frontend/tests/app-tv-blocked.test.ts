// The player in TV mode when the browser refuses to start the sound by itself: it says so, and Play still works.
import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { installSongPlayer } from "./player-page.ts";

const player = installSongPlayer("?id=s1&tv=1");
const { page } = player;
page.el("audio").playResult = () => Promise.reject(new Error("play() failed because the user didn't interact with the document first."));
await import("../js/app.js");
await settle();

test("a blocked autoplay is explained on screen, and the Play button is still there", async () => {
  assert.match(page.el("status").textContent, /^Autoplay was blocked: press Play/);
  assert.equal(page.el("player").hidden, false);
  page.el("audio").paused = true; // a refused play() leaves a real element paused (the fake marks it playing)
  page.el("audio").playResult = () => Promise.resolve();
  await page.el("play").fire("click");
  assert.equal(page.el("audio").played, 2);
});
