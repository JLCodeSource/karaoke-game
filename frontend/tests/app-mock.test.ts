// Characterisation: the player in ?mock=1 mode (invented song, no backend, no microphone).
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer } from "./player-page.ts";

const player = installPlayer("?mock=1");
const { page } = player;
const requests: string[] = [];
setGlobal("navigator", {});
setGlobal(
  "fetch",
  fetchStub((url) => {
    requests.push(url);
    return url.includes("lrclib-words") ? reply({ record_id: 1, fit: "exact", lines: 2, words: 9 }) : reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();
const audio = page.el("audio");
const lines = () => page.el("lyrics").querySelectorAll(".lyric-line");

test("mock mode loads the invented song without a backend", () => {
  assert.equal(page.el("status").textContent, "Mock data mode (no backend)");
  assert.equal(page.el("song-form").hidden, true);
  assert.equal(page.el("account").hidden, true);
  assert.equal(page.el("player").hidden, false);
  assert.equal(page.el("title").textContent, "Mock song (dev data)");
  assert.equal(page.el("check-notes").hidden, true, "the melody check link needs a real song");
  assert.equal(page.el("compare").hidden, true, "so does the listening lab link");
  assert.equal(page.el("word-timing").hidden, true);
  assert.equal(page.el("lyrics-note").hidden, true, "the mock lyrics are timed");
  assert.equal(page.el("lyrics-aligned").hidden, true);
  assert.equal(page.el("lyrics-none").hidden, true);
  assert.equal(page.el("ghost-box").hidden, true);
  assert.equal(page.el("guide-box").hidden, true, "the mock song has no guide vocals");
  assert.match(audio.src, /^blob:/);
  assert.ok(lines().length > 0);
  assert.equal(page.el("time").textContent, "0.0s");
  assert.equal(page.el("key-value").textContent, "Original key");
  assert.equal(page.el("latency").textContent, "0 ms");
  assert.equal(page.el("music-level").value, "1");
  assert.deepEqual(page.el("speed").options.map((o) => o.textContent), ["100%", "90%", "80%", "70%", "60%", "50%"]);
  assert.ok(player.canvasCalls.length > 0, "the roll was drawn");
  assert.equal(page.el("roll").width, 1200, "the canvas is sized for a 2x display");
  assert.equal(page.el("roll").dataset.time, "0.00");
});

test("a key change before the first Play only moves the notes", async () => {
  await page.el("key-up").fire("click");
  assert.equal(page.el("key-value").textContent, "+1");
  assert.equal(page.el("status").textContent, "Mock data mode (no backend)");
  await page.el("key-down").fire("click");
  assert.equal(page.el("key-value").textContent, "Original key");
});

test("in the last seconds before a line the cue counts 3, 2, 1", async () => {
  audio.currentTime = 0.5;
  await audio.fire("seeked");
  assert.equal(page.el("cue").hidden, false);
  assert.match(page.el("cue-count").textContent, /^[123]$/);
  assert.match(page.el("cue-text").textContent, /^Get ready: /);
  audio.currentTime = 0;
  await audio.fire("seeked");
});

test("the intro cue counts down before the first line", () => {
  const roll = page.el("roll");
  audio.currentTime = 0;
  player.windowHandlers["resize"]?.forEach((h) => h());
  assert.equal(roll.width, 1200);
  assert.equal(page.el("cue").hidden, false);
  assert.match(page.el("cue-text").textContent, /^(Next line in \d+ s|Get ready): /);
});

test("Play starts the music and flips to Pause; Pause stops it again", async () => {
  await page.el("play").fire("click");
  assert.equal(audio.played, 1);
  await audio.fire("play");
  assert.equal(page.el("play").textContent, "Pause");
  audio.currentTime = 2.2;
  player.frame();
  assert.equal(page.el("time").textContent, "2.2s");
  await page.el("play").fire("click");
  assert.equal(audio.paused, true);
  await audio.fire("pause");
  assert.equal(page.el("play").textContent, "Play");
  assert.equal(page.el("pitch-trace-download").hidden, true, "no trace without ?debug=pitch");
});

test("the key buttons shift the notes, remember it, and say the browser cannot shift the music", async () => {
  await page.el("key-up").fire("click");
  assert.equal(page.el("key-value").textContent, "+1");
  assert.equal(page.el("status").textContent, "This browser cannot change the key of the music (no Web Audio).");
  await page.el("key-down").fire("click");
  await page.el("key-down").fire("click");
  assert.equal(page.el("key-value").textContent, "\u22121");
  assert.match(player.local.data.get("songKeys") ?? "", /-1/);
  await settle();
});

test("the lyrics and audio-delay buttons nudge their settings and show them", async () => {
  const before = page.el("lyrics-offset").textContent;
  await page.el("lyrics-later").fire("click");
  assert.notEqual(page.el("lyrics-offset").textContent, before);
  await page.el("lyrics-earlier").fire("click");
  assert.equal(page.el("lyrics-offset").textContent, before);
  const delay = page.el("audio-delay-value").textContent;
  await page.el("audio-delay-more").fire("click");
  assert.notEqual(page.el("audio-delay-value").textContent, delay);
  await page.el("audio-delay-less").fire("click");
  assert.equal(page.el("audio-delay-value").textContent, delay);
});

test("the volume sliders are remembered, and the speed menu slows the music with its pitch kept", async () => {
  page.el("music-level").value = "0.4";
  await page.el("music-level").fire("input");
  assert.match(player.local.data.get("mixLevels") ?? "", /0\.4/);
  page.el("guide").value = "0.5";
  await page.el("guide").fire("input");
  page.el("monitor-level").value = "0.3";
  await page.el("monitor-level").fire("input");
  assert.equal(page.el("headphones").hidden, true, "the monitor box is hidden without a microphone");
  page.el("speed").value = "0.5";
  await page.el("speed").fire("change");
  assert.equal(audio.playbackRate, 0.5);
  assert.equal(audio.preservesPitch, true);
});

test("clicking a lyric line loops it, Shift+click extends, and Stop looping clears", async () => {
  assert.equal(page.el("loop-clear").hidden, true);
  const [first, second] = lines();
  await page.el("lyrics").fire("click", { target: first?.children[0] });
  assert.equal(page.el("loop-clear").hidden, false);
  assert.match(page.el("loop-info").textContent, /^Looping .* - turn the microphone on to score each pass$/);
  assert.equal(first?.classList.contains("looped"), true);
  if (lines().length > 1) {
    await page.el("lyrics").fire("click", { target: second, shiftKey: true });
    assert.equal(second?.classList.contains("looped"), true);
  }
  await page.el("lyrics").fire("click", { target: page.el("lyrics") }); // between the lines: nothing
  assert.equal(page.el("loop-clear").hidden, false);
  await page.el("loop-clear").fire("click");
  assert.equal(page.el("loop-clear").hidden, true);
  assert.match(page.el("loop-info").textContent, /^Click a lyric line to loop it/);
});

test("when the song ends inside a loop it goes round again; with no loop and no microphone, nothing else happens", async () => {
  await page.el("lyrics").fire("click", { target: lines()[0] });
  const plays = audio.played;
  await audio.fire("ended");
  assert.equal(audio.played, plays + 1);
  await page.el("loop-clear").fire("click");
  await audio.fire("ended");
  assert.equal(page.el("results").hidden, true, "nobody sang: no results");
  assert.equal(requests.filter((u) => u.includes("/queue")).length, 0, "mock mode never asks for the next turn");
});

test("Restart and Sing again rewind; again also plays", async () => {
  audio.currentTime = 5;
  await page.el("restart").fire("click");
  assert.equal(audio.currentTime, 0);
  audio.currentTime = 5;
  const plays = audio.played;
  await page.el("again").fire("click");
  assert.equal(audio.currentTime, 0);
  assert.equal(audio.played, plays + 1);
});

test("the microphone button reports a browser with no microphone and can be pressed again", async () => {
  await page.el("mic").fire("click");
  assert.match(page.el("status").textContent, /^Microphone unavailable: /);
  assert.equal(page.el("mic").disabled, false);
});

test("Suggest and Find my range ask for the microphone first; Calibrate does nothing without one", async () => {
  await page.el("key-suggest").fire("click");
  assert.equal(page.el("status").textContent, "Turn the microphone on first, then sing your lowest and highest notes.");
  page.el("status").textContent = "";
  await page.el("range-again").fire("click");
  assert.equal(page.el("status").textContent, "Turn the microphone on first, then sing your lowest and highest notes.");
  page.el("status").textContent = "";
  await page.el("calibrate").fire("click");
  assert.equal(page.el("status").textContent, "");
});

test("a saved range is used straight away to suggest a key", async () => {
  player.local.data.set("voiceRange", JSON.stringify({ low: 50, high: 62 }));
  await page.el("key-suggest").fire("click");
  await settle();
  assert.match(page.el("status").textContent, /suits your range|is the closest|This browser cannot/);
});

test("a saved range that is lower, higher or too narrow gets its own wording", async () => {
  for (const [range, wording] of [
    [{ low: 40, high: 54 }, /^.* suits your range \(E2-F#3\), singing an octave lower\.$/],
    [{ low: 75, high: 90 }, /singing an octave higher\.$/],
    [{ low: 62, high: 64 }, /^Nothing fits all of your range \(D4-E4\); .* is the closest/],
  ] as const) {
    player.local.data.set("voiceRange", JSON.stringify(range));
    await page.el("key-suggest").fire("click");
    await settle();
    assert.match(page.el("status").textContent, wording);
  }
});

test("the singer's name is remembered, and the ghost box redraws", async () => {
  page.el("singer").value = "Ann";
  await page.el("singer").fire("change");
  assert.match([...player.local.data.values()].join(" "), /Ann/);
  const calls = player.canvasCalls.length;
  await page.el("ghost").fire("change");
  assert.ok(player.canvasCalls.length > calls);
});

test("Get word timing asks the server and says what it found; the key is kept for the session", async () => {
  await page.el("word-timing-get").fire("click");
  await settle();
  assert.equal(page.el("word-timing-result").textContent, "Enter the game's API key to get word timing.");
  page.el("word-timing-key").value = " k ";
  await page.el("word-timing-get").fire("click");
  await settle();
  assert.match(page.el("word-timing-result").textContent, /^Word timing found: 9 words in 2 lines/);
  assert.equal(player.session.data.get("apiKey"), "k");
});
