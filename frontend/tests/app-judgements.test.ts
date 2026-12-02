// Per-note judgements in the player: a flash as each note ends, a tally on the results screen, kept with the score.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer, manualIntervals, songPayload } from "./player-page.ts";

const player = installPlayer("?id=s1&fakemic=1&singer=Ann");
const { page } = player;
const timers = manualTimers();
const singer = manualIntervals();
const posted: { url: string; body: string }[] = [];
setGlobal("navigator", {});
setGlobal(
  "fetch",
  fetchStub((url, init) => {
    if (init?.method === "POST") posted.push({ url, body: String(init.body ?? "") });
    if (url === "/songs/s1") return reply(songPayload());
    if (url === "/api/v1/me") return reply({ player_id: "p1", name: "Ann P" });
    if (url === "/api/v1/performances") return reply({ rank: 1, personal_best: true });
    if (url.startsWith("/api/v1/songs/s1/leaderboard")) return reply({ entries: [] });
    if (url === "/api/v1/queue") return reply({ version: 1, turns: [] });
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();
const audio = page.el("audio");

const TALLY = /^Perfect (\d+) · Great (\d+) · Good (\d+) · Miss (\d+)$/;
const total = (text: string): number => (TALLY.exec(text) ?? []).slice(1).reduce((sum, n) => sum + Number(n), 0);

function singUntil(end: number): void {
  for (let t = 1; t < end; t += 0.1) {
    audio.currentTime = t;
    singer.tick();
    player.frame();
  }
}

test("as a note ends its judgement flashes near the playhead, then fades", async () => {
  await page.el("play").fire("click");
  await audio.fire("play");
  singUntil(2.0); // the first note (1.0 - 1.8) has ended
  assert.match(page.el("note-flash").className, /^show judgement-(perfect|great|good|miss)$/);
  assert.match(page.el("note-flash").textContent, /^(Perfect|Great|Good|Miss)$/);
  await timers.run();
  assert.doesNotMatch(page.el("note-flash").className, /\bshow\b/);
});

test("the results screen tallies every note, beside the unchanged score line", async () => {
  singUntil(7.5);
  audio.currentTime = 7.5;
  singer.tick();
  await audio.fire("ended");
  await settle();
  assert.match(page.el("judgement-tally").textContent, TALLY);
  assert.equal(total(page.el("judgement-tally").textContent), 6);
  assert.match(page.el("result-detail").textContent, /^\d+ perfect, \d+ good, \d+ ok, \d+ missed - longest streak \d+/);
});

test("the tally is kept on the local board and sent to the server with the score", () => {
  const board = JSON.parse(player.local.data.get("scores:s1") ?? "[]") as { judgements?: Record<string, number> }[];
  const kept = board[0]?.judgements;
  assert.deepEqual(Object.keys(kept ?? {}).sort(), ["good", "great", "miss", "perfect"]);
  assert.equal(Object.values(kept ?? {}).reduce((a, b) => a + b, 0), 6);
  const sent = JSON.parse(posted.find((p) => p.url === "/api/v1/performances")?.body ?? "{}") as { details?: { judgements?: object; counts?: object } };
  assert.deepEqual(sent.details?.judgements, kept);
  assert.ok(sent.details?.counts, "the existing grade counts are still sent");
});

const html = readFileSync(new URL("../player.html", import.meta.url), "utf8");
const css = readFileSync(new URL("../css/player.css", import.meta.url), "utf8"); // the page's rules

test("the flash sits in the stage above the lyrics and asks for no motion under reduced-motion", () => {
  const flash = html.indexOf('id="note-flash"');
  assert.ok(flash > html.indexOf('id="stage"') && flash < html.indexOf('id="lyrics"'));
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)[^}]*#note-flash/);
});
