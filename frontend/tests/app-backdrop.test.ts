// Parallax scenes in the player: the Background picker lists the scenes, remembers the choice, and the roll paints
// the chosen scene under the notes, moving with the song.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, settle } from "./fake-dom.ts";
import { backdropPage } from "./backdrop-page.ts";
import { SCENES, sceneColors } from "../js/backdrop.js";

const { player, roll, xs } = backdropPage("?id=s1", { saved: "stars" });
const { page } = player;
manualTimers();
await import("../js/app.js");
await settle();
const audio = page.el("audio");
const { starFar } = sceneColors(() => "");

/** Draw one frame at song time t, and the x of each far star painted in it. */
function starsAt(t: number): number[] {
  roll.length = 0;
  audio.currentTime = t;
  player.frame();
  return xs(starFar);
}

test("the Background picker lists every scene, with the saved one chosen", () => {
  const box = page.el("backdrop");
  assert.deepEqual(box.options.map((o) => o.value), SCENES.map((s) => s.id));
  assert.deepEqual(box.options.map((o) => o.textContent), SCENES.map((s) => s.label));
  assert.equal(box.value, "stars");
});

test("the roll paints the chosen scene, and it moves on as the song plays", async () => {
  await page.el("play").fire("click");
  await audio.fire("play");
  const early = starsAt(1);
  assert.ok(early.length > 0, "the starfield is painted");
  assert.notDeepEqual(starsAt(3), early, "two seconds on, the stars have moved");
});

test("choosing Plain is remembered, and the roll is painted with no scene", async () => {
  const box = page.el("backdrop");
  box.value = "none";
  await box.fire("change");
  assert.equal(player.local.data.get("karaoke.backdrop"), "none");
  assert.deepEqual(starsAt(4), []);
});
