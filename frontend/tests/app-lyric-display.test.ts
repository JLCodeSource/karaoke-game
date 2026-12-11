// The lyrics' size and contrast: the player draws them as the device last chose, and a change is kept.
import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { installSongPlayer } from "./player-page.ts";

const player = installSongPlayer("?id=s1&singer=Ann");
player.local.setItem("karaoke.lyric-size", "large");
await import("../js/app.js");
await settle();
const { page } = player;

test("the lyrics are drawn in the size this device chose, and the contrast is normal until it chooses", () => {
  assert.equal(page.el("lyric-size").value, "large");
  assert.equal(page.el("lyrics").dataset["lyricSize"], "large");
  assert.equal(page.el("lyric-contrast").value, "normal");
  assert.equal(page.el("lyrics").dataset["lyricContrast"], "normal");
});

test("a change of size or contrast is drawn at once and kept for next time", async () => {
  page.el("lyric-size").value = "huge";
  await page.el("lyric-size").fire("change");
  assert.equal(page.el("lyrics").dataset["lyricSize"], "huge");
  assert.equal(player.local.getItem("karaoke.lyric-size"), "huge");
  page.el("lyric-contrast").value = "high";
  await page.el("lyric-contrast").fire("change");
  assert.equal(page.el("lyrics").dataset["lyricContrast"], "high");
  assert.equal(player.local.getItem("karaoke.lyric-contrast"), "high");
});
