// Low motion in the player: the setting is remembered, and while it is on the roll steps about eight times a second
// instead of every frame, and the scene behind the notes holds still.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { backdropPage } from "./backdrop-page.ts";
import { sceneColors } from "../js/backdrop.js";

const { player, roll, xs } = backdropPage("?id=s1", { saved: "skyline" });
const { page } = player;
player.local.setItem("karaoke.low-motion", "1");
page.el("low-motion").checked = false; // as player.html has it: unchecked until the saved choice is restored
let ms = 0;
setGlobal("performance", { now: () => ms });
manualTimers();
await import("../js/app.js");
await settle();
const audio = page.el("audio");
const canvas = page.el("roll");
const { far } = sceneColors(() => "");

/** One animation frame at `at` ms on the clock, with the song at `t` seconds; the time the roll was last drawn at. */
function frameAt(at: number, t: number): string | undefined {
  ms = at;
  audio.currentTime = t;
  player.frame();
  return canvas.dataset.time;
}

test("the Low motion box shows the saved choice", () => {
  assert.equal(page.el("low-motion").checked, true);
});

test("with low motion the roll steps in fewer, larger steps, and the scene holds still", async () => {
  await page.el("play").fire("click");
  await audio.fire("play");
  ms = 1000;
  assert.equal(frameAt(1000, 1), "1.00");
  assert.equal(frameAt(1016, 1.016), "1.00", "a frame 16 ms later draws nothing");
  assert.equal(frameAt(1100, 1.1), "1.00");
  assert.equal(frameAt(1130, 1.13), "1.13", "an eighth of a second on, the roll moves");
  roll.length = 0;
  frameAt(1300, 1.3);
  const towers = xs(far);
  assert.ok(towers.length > 0, "the skyline is painted");
  roll.length = 0;
  frameAt(5300, 5.3);
  assert.deepEqual(xs(far), towers, "the scene does not move");
});

test("turning low motion off is remembered, and the roll steps every frame again", async () => {
  const box = page.el("low-motion");
  box.checked = false;
  await box.fire("change");
  assert.equal(player.local.data.get("karaoke.low-motion"), "0");
  assert.equal(frameAt(6000, 6), "6.00");
  assert.equal(frameAt(6016, 6.016), "6.02");
});
