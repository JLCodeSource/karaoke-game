// The separation selector on a real song: shown when the song has several options, and choosing one plays its stems
// from where the song was.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer, songPayload } from "./player-page.ts";

const player = installPlayer("?id=s1");
const { page } = player;
manualTimers();
setGlobal("navigator", {});
let stems: { status: number; body: object } = { status: 200, body: { active: "high", options: ["fast", "high", "melband"] } };
setGlobal(
  "fetch",
  fetchStub((url) => {
    if (url === "/songs/s1") return reply(songPayload());
    if (url === "/api/v1/songs/s1/stems") return reply(stems.body, { status: stems.status });
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();
const audio = page.el("audio");
const guide = page.el("guide-audio");

test("a song with several options offers them, the active one chosen", () => {
  const box = page.el("stems-box");
  assert.equal(box.hidden, false);
  const select = page.el("stems");
  assert.deepEqual(
    select.options.map((o) => [o.value, o.textContent]),
    [["fast", "Fast"], ["high", "High"], ["melband", "Melband"]],
  );
  assert.equal(select.value, "high");
});

test("choosing another option plays its stems from the same moment", async () => {
  audio.currentTime = 31.5;
  audio.paused = false;
  page.el("stems").value = "melband";
  await page.el("stems").fire("change");
  assert.equal(audio.src, "/data/accompaniment/s1?option=melband");
  assert.equal(guide.src, "/data/vocals/s1?option=melband");
  audio.currentTime = 0;
  await audio.fire("loadedmetadata");
  assert.equal(audio.currentTime, 31.5);
});
