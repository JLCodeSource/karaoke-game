// Characterisation: a real song (?id=) sung by the pretend singer (?fakemic=1), signed in, with ?debug=pitch.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer, manualIntervals, singThrough, songPayload } from "./player-page.ts";

const player = installPlayer("?id=s1&fakemic=1&debug=pitch&singer=Ann");
const { page } = player;
const timers = manualTimers();
const singer = manualIntervals();
const posted: { url: string; body: string }[] = [];
let traceStatus = 200;
let queueTurns: object[] = [];
let nextTurn: object | null = null;
let nextFails = false;
const { location } = player;
setGlobal("navigator", {});
setGlobal(
  "fetch",
  fetchStub((url, init) => {
    if (init?.method === "POST") posted.push({ url, body: String(init.body ?? "") });
    if (url === "/songs/s1") return reply(songPayload());
    if (url === "/api/v1/me") return reply({ player_id: "p1", name: "Ann P" });
    if (url === "/api/v1/debug/pitch-traces") return reply({ trace_id: "t1" }, { status: traceStatus });
    if (url === "/api/v1/performances") return reply({ rank: 2, personal_best: true });
    if (url.startsWith("/api/v1/songs/s1/leaderboard")) return reply({ entries: [{ name: "Bo", score: 90, player_id: "p2" }, { name: "Ann P", score: 80, player_id: "p1" }] });
    if (url === "/api/v1/queue") return reply({ version: 1, turns: queueTurns });
    if (url === "/api/v1/queue/next") {
      if (nextFails) return reply({ detail: "queue broke" }, { status: 500 });
      return reply({ turn: nextTurn });
    }
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();
const audio = page.el("audio");

/** The pretend singer reports for a moment of the song. */
function sing(at: number): void {
  audio.currentTime = at;
  singer.tick();
}

test("a real song is fetched, titled for the singer, and the pretend microphone is on", () => {
  assert.equal(page.el("title").textContent, "Ann singing Invented Song - Nobody");
  assert.equal(page.el("check-notes").hidden, false);
  assert.equal(page.el("check-notes").href, "melody.html?id=s1");
  assert.equal(page.el("compare").hidden, false);
  assert.equal(page.el("compare").href, "lab.html?id=s1");
  assert.equal(page.el("status").textContent, "");
  assert.equal(page.el("account-link").textContent, "Ann P");
  assert.equal(page.el("account-link").title, "Signed in: sign out or switch");
  assert.equal(page.el("guide-audio").src, "/data/vocals/s1");
  assert.equal(page.el("guide-box").hidden, false);
  assert.equal(page.el("lyrics-aligned").hidden, false);
  assert.equal(page.el("word-timing").hidden, true, "word timing is a host's tool, and Ann is no host");
  assert.equal(page.el("mic").textContent, "Microphone on");
  assert.equal(page.el("calibrate").disabled, true, "the pretend singer cannot be calibrated");
  assert.equal(page.el("score-box").hidden, false);
  assert.equal(singer.live(), 1);
  assert.equal(page.el("lyrics-offset").textContent, "+0.25 s");
});

test("each report shows the pitch and the raw readings, and Calibrate refuses", async () => {
  sing(1.2);
  assert.match(page.el("pitch").textContent, /^C4|^[A-G]/);
  assert.equal(page.el("pitch-debug").hidden, false);
  assert.match(page.el("pitch-debug").textContent, /^- Hz {2}clarity 0\.00 {2}level 0\.200$/);
  sing(5.0); // the fifth note is a rest
  assert.equal(page.el("pitch").textContent, "-");
  page.el("calibrate").disabled = false;
  await page.el("calibrate").fire("click");
  assert.equal(page.el("calibrate").disabled, false);
});

test("while playing, frames are scored and traced, lines are flashed, and the roll shows the trail and score", async () => {
  await page.el("play").fire("click");
  await audio.fire("play");
  for (let t = 1.0; t < 7.5; t += 0.1) {
    sing(t);
    player.frame();
  }
  assert.ok(Number(page.el("score").textContent) > 50, `score ${page.el("score").textContent}`);
  assert.equal(page.el("score").dataset["value"], page.el("score").textContent);
  assert.match(page.el("line-flash").className, /^show rating-/);
  await timers.run(); // the flash fades
  assert.doesNotMatch(page.el("line-flash").className, /\bshow\b/);
});

test("pausing uploads the pitch trace and offers it for download", async () => {
  audio.paused = false;
  await audio.fire("pause");
  await settle();
  assert.equal(page.el("pitch-trace-download").hidden, false);
  assert.match(page.el("pitch-trace-download").textContent, /^Download pitch trace \(\d+ frames\)$/);
  assert.match(page.el("pitch-trace-download").download, /\.json$/);
  assert.equal(page.el("pitch-trace-note").textContent, "Pitch trace uploaded (t1).");
  assert.equal(posted.filter((p) => p.url === "/api/v1/debug/pitch-traces").length, 1);

  traceStatus = 500;
  audio.paused = false;
  await audio.fire("play");
  sing(2.0);
  await audio.fire("pause");
  await settle();
  assert.equal(page.el("pitch-trace-note").textContent, "Pitch trace not uploaded: upload refused (500).");
  assert.equal(page.el("play").textContent, "Play");
});

test("the song ending shows the results, saves them for the signed-in player and offers the next turn", async () => {
  queueTurns = [{ entry_id: "e1", song_id: "s2", title: "Other", singers: ["Cy"], status: "waiting" }];
  nextTurn = queueTurns[0] ?? null;
  await audio.fire("play");
  sing(7.5);
  await audio.fire("ended");
  await settle();
  assert.equal(page.el("results").hidden, false);
  assert.ok(Number(page.el("final-score").textContent) > 50);
  assert.match(page.el("result-detail").textContent, /^\d+ perfect, \d+ good, \d+ ok, \d+ missed - longest streak \d+ - your best yet: its line is your ghost next time$/);
  assert.equal(page.el("ghost-box").hidden, false, "a new best is kept as the ghost");
  assert.equal(page.el("ghost-best").textContent, page.el("final-score").textContent);
  assert.equal(page.el("result-badge").textContent, "", "a first score has nothing to beat");
  assert.equal(page.el("leaderboard").children.length, 1);
  assert.equal(page.el("line-breakdown").children.length, 3);
  assert.equal(page.el("saved").textContent, "New personal best - 2nd on this song");
  assert.deepEqual(page.el("board").children.map((li) => [li.textContent, li.className]), [["Bo  90", ""], ["Ann P  80", "me"]]);
  assert.equal(page.el("board-box").hidden, false);
  assert.equal(page.el("next-up").hidden, false);
  assert.equal(page.el("next-up-text").textContent, "Cy - Other");
  const saved = posted.find((p) => p.url === "/api/v1/performances");
  assert.equal(JSON.parse(saved?.body ?? "{}").song_id, "s1");
});

test("Start on the next-up card opens the next turn; an empty or failing queue says so", async () => {
  await page.el("next-up-go").fire("click");
  assert.equal(location.href, "?id=s2&singer=Cy&queue=1&debug=pitch");
  nextTurn = null;
  await page.el("next-up-go").fire("click");
  assert.equal(page.el("status").textContent, "Nobody is waiting in the queue.");
  nextFails = true;
  await page.el("next-up-go").fire("click");
  assert.equal(page.el("status").textContent, "queue broke");
});

test("a score that tops a board of others is a new best, and one that beats only your own is your best yet", async () => {
  page.el("singer").value = "Ann";
  player.local.data.set("scores:s1", JSON.stringify([{ name: "Zed", score: 1, at: 1 }]));
  await page.el("again").fire("click");
  await singThrough(audio, singer.tick);
  await settle();
  assert.equal(page.el("result-badge").textContent, "New best for this song!");
  assert.equal(page.el("leaderboard").querySelector(".mine")?.textContent?.startsWith("Ann"), true);
  player.local.data.set("scores:s1", JSON.stringify([{ name: "Zed", score: 100, at: 1 }, { name: "Ann", score: 1, at: 2 }]));
  await page.el("again").fire("click");
  await singThrough(audio, singer.tick);
  await settle();
  assert.equal(page.el("result-badge").textContent, "Your best yet!");
  player.local.data.delete("scores:s1");
});

test("a lower second score shows the board, is not a new ghost, and Practise loops that line and plays", async () => {
  page.el("singer").value = "Ann";
  await page.el("again").fire("click");
  assert.equal(page.el("results").hidden, true);
  sing(7.5); // sings nothing new: silence over the song so far scores low
  await audio.fire("ended");
  await settle();
  assert.equal(page.el("results").hidden, false);
  assert.doesNotMatch(page.el("result-detail").textContent, /ghost next time/);
  const plays = audio.played;
  await page.el("line-breakdown").children[1]?.querySelector("button")?.fire("click");
  assert.equal(page.el("results").hidden, true);
  assert.match(page.el("loop-info").textContent, /^Looping /);
  assert.equal(audio.played, plays + 1);
});

test("a pass of the practice loop is shown with its percent", async () => {
  audio.paused = false;
  for (let t = 2; t < 9; t += 0.25) {
    audio.currentTime = t;
    await audio.fire("seeked");
  }
  assert.match(page.el("loop-info").textContent, /^Looping lines? .* - pass \d+: \d+% \(best \d+%\)$/);
});

test("Suggest finds your range by listening to two held notes, then picks a key", async () => {
  await page.el("loop-clear").fire("click");
  audio.paused = false;
  const first = page.el("key-suggest").fire("click");
  await settle();
  assert.equal(audio.paused, true);
  assert.equal(page.el("status").textContent, "Sing your lowest comfortable note and hold it...");
  for (let i = 0; i < 8; i++) sing(1.2);
  await timers.run();
  await settle();
  assert.equal(page.el("status").textContent, "Now your highest comfortable note, and hold it...");
  for (let i = 0; i < 8; i++) sing(4.2);
  await timers.run();
  await first;
  await settle();
  assert.match(page.el("status").textContent, /suits your range|is the closest/);
  assert.match(player.local.data.get("voiceRange") ?? "", /low/);
});

test("when too little was sung to hear two notes, it says so and keeps the old range", async () => {
  player.local.data.delete("voiceRange");
  const run = page.el("range-again").fire("click");
  await settle();
  await timers.run();
  await settle();
  await timers.run();
  await run;
  assert.equal(page.el("status").textContent, "Could not hear two steady notes - try again, a little louder.");
  assert.equal(player.local.data.has("voiceRange"), false);
});

test("one choice hears the vocals, the backing or both, moves the sliders, and is remembered for this song", async () => {
  const mode = page.el("mix-mode");
  assert.equal(mode.value, "backing", "the default mix is the backing alone");
  mode.value = "vocals";
  await mode.fire("change");
  assert.equal(page.el("music-level").value, "0");
  assert.equal(page.el("guide").value, "1");
  assert.deepEqual(JSON.parse(player.local.data.get("mixLevels:s1") ?? "null"), { music: 0, guide: 1, monitor: 0 });
  mode.value = "both";
  await mode.fire("change");
  assert.deepEqual(JSON.parse(player.local.data.get("mixLevels:s1") ?? "null"), { music: 1, guide: 1, monitor: 0 });
  page.el("guide").value = "0.4";
  await page.el("guide").fire("input");
  assert.equal(mode.value, "custom", "a slider moved by hand fits no mode");
});
