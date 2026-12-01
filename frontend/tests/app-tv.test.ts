// The player in TV mode (?tv=1, inside the TV page's frame): it starts the song by itself, tells the page about the
// score and the end, and leaves the queue to the TV page.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer, manualIntervals, singThrough, songPayload } from "./player-page.ts";

const player = installPlayer("?id=s1&fakemic=1&tv=1&singer=Ann");
const { page } = player;
const singer = manualIntervals();
const posted: { message: { type: string; score: number }; origin: string }[] = [];
const frame = { postMessage: (message: { type: string; score: number }, origin: string) => void posted.push({ message, origin }) };
setGlobal("window", { ...(globalThis as unknown as { window: object }).window, parent: frame });
const requests: string[] = [];
setGlobal("navigator", {});
setGlobal("prompt", () => null); // a guest is asked for a name to keep the score under: nobody answers
setGlobal(
  "fetch",
  fetchStub((url) => {
    requests.push(url);
    if (url === "/songs/s1") return reply(songPayload());
    if (url === "/api/v1/queue") return reply({ version: 1, turns: [{ entry_id: "e2", song_id: "s2", title: "Another", singers: [], status: "waiting" }] });
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();
const audio = page.el("audio");

test("the song starts without anyone pressing Play", () => {
  assert.equal(audio.played, 1);
});

test("singing reports the live score to the TV page, then the final score when the song ends", async () => {
  await singThrough(audio, singer.tick);
  const scores = posted.filter((p) => p.message.type === "score");
  assert.ok(scores.length > 0, "scores were reported while singing");
  assert.equal(new Set(scores.map((p) => p.origin)).size, 1);
  assert.equal(posted.at(-1)?.message.type, "ended");
  assert.equal(posted.at(-1)?.message.score, Number(page.el("final-score").textContent));
});

test("the player offers the TV page the song's sound for the performance video (nothing without Web Audio)", () => {
  const hook = (globalThis as unknown as { window: Record<string, unknown> }).window["karaokeBacking"];
  assert.equal(typeof hook, "function");
  assert.equal((hook as () => unknown)(), null, "this page has no Web Audio mixer to tap");
});

test("the player's own 'next up' bar stays hidden: the TV page runs the queue", () => {
  assert.equal(page.el("next-up").hidden, true);
  assert.ok(!requests.includes("/api/v1/queue"));
});
