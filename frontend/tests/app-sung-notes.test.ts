// The player leaves out the notes where there are no lyrics: they are not on the roll and not in the score.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { backdropPage } from "./backdrop-page.ts";
import { fetchStub, reply } from "./helpers.ts";
import { manualIntervals, singThrough, songPayload } from "./player-page.ts";

const { player, roll } = backdropPage("?id=s1&fakemic=1", { saved: "none" });
const { page } = player;
const song = songPayload();
const outro = { pitch: 64, start: 20, duration: 1 };
setGlobal("fetch", fetchStub((url) => (url === "/songs/s1" ? reply({ ...song, melody_notes: [...(song["melody_notes"] as object[]), outro] }) : reply({}, { status: 404 }))));
setGlobal("prompt", () => null);
manualTimers();
const singer = manualIntervals();
await import("../js/app.js");
await settle();
const audio = page.el("audio");
/** The rects filled in a note's colour on the frame at song time t. */
function notesDrawn(t: number): number {
  roll.length = 0;
  audio.currentTime = t;
  player.frame();
  return roll.filter((r) => r.color === "#818cf8" || r.color === "#f472b6").length;
}

test("the roll has no note where there are no lyrics", async () => {
  await audio.fire("play");
  assert.ok(notesDrawn(1) > 0, "the sung notes are drawn");
  assert.equal(notesDrawn(20), 0);
});

test("nor does the score count one", async () => {
  audio.currentTime = 0;
  await page.el("restart").fire("click");
  await singThrough(audio, () => singer.tick());
  await settle();
  const counted = [...page.el("result-detail").textContent.matchAll(/(\d+) (?:perfect|good|ok|missed)/g)];
  assert.equal(counted.reduce((sum, m) => sum + Number(m[1]), 0), 6, "six sung notes, not seven");
});
