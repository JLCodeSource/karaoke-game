// Combos in the player: the running combo near the judgement flash, the best combo and combo score on the results
// screen, and both kept with the result.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer, manualIntervals, songPayload } from "./player-page.ts";

const player = installPlayer("?id=s1&fakemic=1&singer=Ann");
const { page } = player;
manualTimers();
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

function singUntil(end: number): void {
  for (let t = 1; t < end; t += 0.1) {
    audio.currentTime = t;
    singer.tick();
    player.frame();
  }
}

test("the combo shows once a few good notes in a row have ended, and not before", async () => {
  await page.el("play").fire("click");
  await audio.fire("play");
  singUntil(2.0); // one note has ended
  assert.doesNotMatch(page.el("combo-flash").className, /\bshow\b/);
  singUntil(5.0); // four notes have ended
  assert.match(page.el("combo-flash").className, /\bshow\b/);
  assert.match(page.el("combo-flash").textContent, /^\d+ in a row/);
});

test("restarting clears the combo", async () => {
  assert.match(page.el("combo-flash").className, /\bshow\b/, "it was showing before the restart");
  await page.el("restart").fire("click");
  assert.doesNotMatch(page.el("combo-flash").className, /\bshow\b/);
});

const COMBO_RESULT = /^Best combo (\d+) · Combo score (\d+)$/;

test("the results screen shows the best combo and combo score, beside the unchanged score line", async () => {
  // the first test left the audio playing: a second click on Play would pause it
  singUntil(7.5);
  audio.currentTime = 7.5;
  singer.tick();
  await audio.fire("ended");
  await settle();
  assert.match(page.el("combo-result").textContent, COMBO_RESULT);
  assert.ok(Number(COMBO_RESULT.exec(page.el("combo-result").textContent)?.[1]) >= 3, "six sung notes build a combo");
  assert.match(page.el("result-detail").textContent, /^\d+ perfect, \d+ good, \d+ ok, \d+ missed - longest streak \d+/);
});

test("the combo is kept on the local board and sent to the server with the score", () => {
  const [, best, score] = COMBO_RESULT.exec(page.el("combo-result").textContent) ?? [];
  const board = JSON.parse(player.local.data.get("scores:s1") ?? "[]") as { combo?: unknown }[];
  assert.deepEqual(board[0]?.combo, { best: Number(best), score: Number(score) });
  const sent = JSON.parse(posted.find((p) => p.url === "/api/v1/performances")?.body ?? "{}") as { details?: { combo?: unknown; judgements?: object; counts?: object } };
  assert.deepEqual(sent.details?.combo, board[0]?.combo);
  assert.ok(sent.details?.judgements && sent.details.counts, "the tally and the grade counts are still sent");
});

const html = readFileSync(new URL("../player.html", import.meta.url), "utf8");
const css = readFileSync(new URL("../css/player.css", import.meta.url), "utf8"); // the page's rules

test("the combo sits in the stage above the lyrics, off the judgement flash, and asks for no motion under reduced-motion", () => {
  const combo = html.indexOf('id="combo-flash"');
  assert.ok(combo > html.indexOf('id="stage"') && combo < html.indexOf('id="lyrics"'));
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)[^}]*#combo-flash/);
  assert.match(css, /#combo-flash \{[^}]*pointer-events: none/);
});
