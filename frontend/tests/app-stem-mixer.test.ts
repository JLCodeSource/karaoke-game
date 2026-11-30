// The stem mixer on a real song: a song whose option kept its stems apart gets mute and solo buttons, which silence the
// backing track and play the stems in its place. (No Web Audio here, so the mixer sets the elements' own volumes.)
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle, type FakeElement } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer, songPayload } from "./player-page.ts";

const { page, local } = installPlayer("?id=s1");
manualTimers();
setGlobal("navigator", {});
const stems = { active: "stems6", options: ["high", "stems6"], stems: { stems6: ["piano", "drums"] } };
setGlobal(
  "fetch",
  fetchStub((url) => {
    if (url === "/songs/s1") return reply(songPayload());
    if (url === "/api/v1/songs/s1/stems") return reply(stems);
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();
const audio = page.el("audio");
const guide = page.el("guide-audio");
const rows = page.el("stem-mixer");
const button = (stem: string, kind: "mute" | "solo"): FakeElement => {
  const found = rows.querySelectorAll(`button.stem-${kind}`).find((b) => b.dataset["stem"] === stem);
  if (!found) throw new Error(`no ${kind} button for ${stem}`);
  return found;
};
const volume = (el: FakeElement): unknown => (el as unknown as { volume?: number }).volume;

test("the active option's kept stems get a row each, with the vocals first", () => {
  assert.equal(page.el("stem-mixer-box").hidden, false);
  assert.deepEqual(
    rows.querySelectorAll(".stem").map((row) => row.querySelector("span")?.textContent),
    ["Vocals", "Drums", "Piano"],
  );
});

test("muting the drums silences the backing track and brings in the vocals and the other stems", async () => {
  await page.el("play").fire("click"); // the mixer is made on the first press of Play
  assert.equal(volume(audio), 1);
  assert.equal(volume(guide), 0);
  await button("drums", "mute").fire("click");
  assert.equal(volume(audio), 0);
  assert.equal(volume(guide), 1);
});

test("while stems are mixed the volume sliders do not bring the backing track back", async () => {
  page.el("music-level").value = "0.6";
  await page.el("music-level").fire("input");
  assert.equal(volume(audio), 0);
  assert.equal(JSON.parse(local.data.get("mixLevels:s1") ?? "{}").music, 0.6, "but the slider's level is remembered");
});

test("clearing the mute gives the sliders' levels back", async () => {
  await button("drums", "mute").fire("click");
  assert.equal(volume(audio), 0.6);
  assert.equal(volume(guide), 0);
});

test("choosing another separation option offers that option's stems", async () => {
  await button("piano", "solo").fire("click");
  page.el("stems").value = "high";
  await page.el("stems").fire("change");
  assert.equal(page.el("stem-mixer-box").hidden, true, "the option kept none apart");
  assert.equal(volume(audio), 0.6, "and the solo is gone");
});
