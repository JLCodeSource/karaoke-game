// With the system asking for reduced motion, the chosen scene is still painted but stays where it starts.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, settle } from "./fake-dom.ts";
import { backdropPage } from "./backdrop-page.ts";
import { sceneColors } from "../js/backdrop.js";

const { player, roll, xs } = backdropPage("?id=s1", { saved: "skyline", reducedMotion: true });
const { page } = player;
manualTimers();
await import("../js/app.js");
await settle();
const audio = page.el("audio");
const { far } = sceneColors(() => "");

test("with prefers-reduced-motion the skyline is painted and holds still as the song plays", async () => {
  await page.el("play").fire("click");
  await audio.fire("play");
  const towersAt = (t: number): number[] => {
    roll.length = 0;
    audio.currentTime = t;
    player.frame();
    return xs(far);
  };
  const early = towersAt(1);
  assert.ok(early.length > 0, "the skyline is painted");
  assert.deepEqual(towersAt(5), early);
});
