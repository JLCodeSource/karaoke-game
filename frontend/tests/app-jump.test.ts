// Back 5 s and Forward 5 s, on buttons and the arrow keys: the song, the lyrics and the guide vocals move together,
// and a run that jumped is practice: its score is shown but goes on no board.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fakeEvent, manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { installSongPlayer, manualIntervals, singThrough } from "./player-page.ts";

const player = installSongPlayer("?id=s1&fakemic=1");
const { page } = player;
const sent: { type: string; details?: object }[] = [];
(globalThis as unknown as { window: { parent: object } }).window.parent = { postMessage: (m: { type: string }) => void sent.push(m) };
let asked = 0; // the guest's "keep this score under a name" prompt
setGlobal("prompt", () => (asked++, null));
manualTimers();
const singer = manualIntervals();
await import("../js/app.js");
await settle();
const audio = page.el("audio");
const active = (): string => page.el("lyrics").children.findIndex((line) => line.classList.contains("active")).toString();

/** Press a key with the page (or `target`) focused; true when the player took it. */
function key(name: string, fields: { target?: unknown; ctrlKey?: boolean } = {}): boolean {
  const event = fakeEvent("keydown", { key: name, ...fields });
  for (const handler of player.windowHandlers["keydown"] ?? []) (handler as (e: unknown) => void)(event);
  return event.defaultPrevented;
}

test("Forward 5 s and Back 5 s move the song, and the lyrics with it", async () => {
  audio.currentTime = 0.5;
  await page.el("forward").fire("click");
  assert.equal(audio.currentTime, 5.5);
  assert.equal(active(), "2", "the third line is being sung");
  await page.el("back").fire("click");
  assert.equal(audio.currentTime, 0.5);
  assert.equal(active(), "-1", "before the first line again");
});

test("the right and left arrows do the same", () => {
  audio.currentTime = 6;
  assert.equal(key("ArrowLeft"), true);
  assert.equal(audio.currentTime, 1);
  assert.equal(key("ArrowRight"), true);
  assert.equal(audio.currentTime, 6);
});

test("an arrow meant for a slider, a picker or the browser is left alone", () => {
  audio.currentTime = 6;
  assert.equal(key("ArrowLeft", { target: page.el("music-level") }), false);
  assert.equal(key("ArrowLeft", { target: page.el("speed") }), false);
  assert.equal(key("ArrowLeft", { ctrlKey: true }), false);
  assert.equal(key("a"), false);
  assert.equal(audio.currentTime, 6);
});

test("a run that jumped shows its score as practice and posts it nowhere", async () => {
  audio.currentTime = 0;
  await page.el("restart").fire("click");
  await page.el("forward").fire("click");
  await singThrough(audio, () => singer.tick());
  await settle();
  assert.match(page.el("result-badge").textContent, /Practice run/);
  assert.equal(page.el("leaderboard").children.length, 0);
  assert.equal(asked, 0, "no guest score is offered");
  const ended = sent.filter((m) => m.type === "ended").at(-1);
  assert.ok(ended && ended.details === undefined, "the TV keeps no result either");
});

test("Sing again starts a run that counts", async () => {
  audio.currentTime = 7.5;
  await page.el("again").fire("click");
  await singThrough(audio, () => singer.tick());
  await settle();
  assert.doesNotMatch(page.el("result-badge").textContent, /Practice run/);
  assert.equal(page.el("leaderboard").children.length, 1);
  assert.equal(asked, 1);
});
