// Characterisation: a real song sung into a microphone (the laptop's, then a phone's), with the Web Audio mixer,
// the key shifter, the monitor, calibration and a saved take.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fakeEvent, manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { FakeAudioContext, FakeWorkletNode, installAudio } from "./fake-audio.ts";
import { FakeMediaStream, FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { fetchStub, reply, roomReply } from "./helpers.ts";
import { installPlayer, songPayload } from "./player-page.ts";

const player = installPlayer("?id=s1&debug");
const { page } = player;
const timers = manualTimers();
const laptop = fakeStream(["audio"]);
installAudio(laptop);
setGlobal("WebSocket", FakeSocket);
setGlobal("RTCPeerConnection", FakePc);
setGlobal("MediaStream", FakeMediaStream);
let clock = 0;
let saveStatus = 200;
setGlobal("performance", { now: () => clock });
const requests: { url: string; method: string }[] = [];
setGlobal(
  "fetch",
  fetchStub((url, init) => {
    requests.push({ url, method: init?.method ?? "GET" });
    if (url === "/songs/s1") return reply(songPayload({ vocal_audio_url: null }));
    if (url === "/api/v1/me") return reply({ player_id: "p1", name: "Ann P" });
    if (url === "/api/v1/phone/rooms") return roomReply();
    if (url.startsWith("/api/v1/recordings")) return reply({ recording_id: "rec1" });
    if (url === "/api/v1/performances") return reply({}, { status: saveStatus });
    if (url.startsWith("/api/v1/songs/s1/leaderboard")) return reply({ entries: [] });
    if (url === "/api/v1/queue") return reply({ version: 1, turns: [] });
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();
const audio = page.el("audio");
const stretches = () => FakeWorkletNode.all.filter((n) => n.name === "signalsmith-stretch");

test("the first Play makes the Web Audio mixer, resumes it and starts the music", async () => {
  assert.equal(page.el("guide-box").hidden, true, "no guide vocals on this song");
  await page.el("play").fire("click");
  assert.equal(FakeAudioContext.all.length, 1);
  assert.equal(audio.played, 1);
  await audio.fire("play");
  assert.equal(page.el("play").textContent, "Pause");
});

test("a key change moves the notes, loads the pitch shifter once and holds back the song clock by its delay", async () => {
  await page.el("key-up").fire("click");
  await settle();
  assert.equal(page.el("key-value").textContent, "+1");
  assert.equal(stretches().length, 1);
  assert.deepEqual(stretches()[0]?.calls.map((c) => c[0]), ["start", "schedule", "latency"]);
  assert.deepEqual(stretches()[0]?.calls[1], ["schedule", { semitones: 1 }]);
  await page.el("key-up").fire("click");
  await settle();
  assert.equal(stretches().length, 1, "one shifter per page");
  assert.deepEqual(stretches()[0]?.calls.at(-2), ["schedule", { semitones: 2 }]);
  assert.equal(page.el("status").textContent, "");
});

test("two key changes made before the shifter is ready: the earlier is dropped, and the last one wins", async () => {
  const down = page.el("key-down").onclick;
  down?.(fakeEvent("click")); // both before the first has heard back from the shifter
  down?.(fakeEvent("click"));
  await settle();
  assert.equal(page.el("key-value").textContent, "Original key");
  assert.equal(stretches()[0]?.calls.filter((c) => c[0] === "schedule").length, 2, "neither reached the shifter: the key ended at the original, which takes it out");
});

test("a key change overtaken while the shifter reports its delay still leaves the later key in force", async () => {
  FakeWorkletNode.holdLatency = true;
  await page.el("key-up").fire("click");
  await settle(); // scheduled, waiting for the delay
  await page.el("key-up").fire("click");
  await settle();
  FakeWorkletNode.releaseLatency();
  await settle();
  FakeWorkletNode.holdLatency = false;
  assert.equal(page.el("key-value").textContent, "+2");
  assert.deepEqual(stretches()[0]?.calls.filter((c) => c[0] === "schedule").at(-1), ["schedule", { semitones: 2 }]);
  await page.el("key-down").fire("click");
  await page.el("key-down").fire("click");
  await settle();
});

test("back to the original key takes the shifter out", async () => {
  await page.el("key-down").fire("click");
  await settle();
  assert.equal(page.el("key-value").textContent, "−1");
  await page.el("key-up").fire("click");
  await settle();
  assert.equal(page.el("key-value").textContent, "Original key");
});

test("the microphone opens, the monitor is offered, and the headphones warning follows the monitor level", async () => {
  await page.el("mic").fire("click");
  assert.equal(page.el("mic").attributes["aria-pressed"], "true");
  assert.equal(page.el("mic").attributes["aria-label"], "Microphone, on");
  assert.equal(page.el("mic").disabled, false, "a live microphone does not read as greyed out");
  await page.el("mic").fire("click"); // already on: nothing is opened again
  await settle();
  assert.equal(page.el("calibrate").disabled, false);
  assert.equal(page.el("score-box").hidden, false);
  assert.equal(page.el("monitor-box").hidden, false);
  assert.equal(page.el("headphones").hidden, true);
  page.el("monitor-level").value = "0.5";
  await page.el("monitor-level").fire("input");
  assert.equal(page.el("headphones").hidden, false);
  page.el("monitor-level").value = "0";
  await page.el("monitor-level").fire("input");
  assert.equal(page.el("headphones").hidden, true);
  FakeWorkletNode.pitch.hear(60);
  assert.equal(page.el("pitch").textContent, "C4");
  assert.equal(page.el("pitch-debug").textContent, "261.6 Hz  clarity 0.90  level 0.200");
  FakeWorkletNode.pitch.hear(null, 0);
  assert.equal(page.el("pitch").textContent, "-");
});

test("Calibrate plays four clicks, hears the taps, and sets the latency", async () => {
  const mic = FakeWorkletNode.pitch;
  clock = 0;
  const run = page.el("calibrate").fire("click");
  await settle();
  assert.equal(page.el("calibrate").disabled, true);
  assert.equal(page.el("status").textContent, 'Tap, clap or say "ta" on each click...');
  for (const click of [0.6, 1.4, 2.2, 3.0]) {
    clock = (click + 0.12) * 1000;
    mic.hear(60, 0.5);
    clock += 100;
    mic.hear(null, 0);
  }
  mic.say({ type: "pitch", hz: null, clarity: 0, contextTime: 0 }); // a report with no level counts as silence
  await timers.run();
  await run;
  assert.equal(page.el("status").textContent, "Latency set to 120 ms.");
  assert.equal(page.el("latency").textContent, "120 ms");
  assert.equal(page.el("calibrate").disabled, false);
  assert.ok(Math.abs(Number(player.local.data.get("karaoke.latency")) - 0.12) < 1e-9);
});

test("Calibrate with no taps heard says so and leaves the latency", async () => {
  clock = 0;
  const run = page.el("calibrate").fire("click");
  await settle();
  await timers.run();
  await run;
  assert.equal(page.el("status").textContent, "Could not hear enough taps - try again a little louder.");
  assert.equal(page.el("latency").textContent, "120 ms");
});

test("the phone link takes over from the laptop microphone, with its network delay", async () => {
  await page.el("phone").fire("click");
  await settle();
  assert.equal(page.el("phone-qr").children[0]?.tagName, "svg");
  FakeSocket.last.receive({ type: "offer", description: { type: "offer", sdp: "x" } });
  await settle();
  const phone = fakeStream(["audio", "video"]);
  FakePc.last.ontrack?.({ streams: [phone] });
  await settle();
  assert.equal(laptop.stopped, 1, "the laptop microphone was stopped");
  assert.equal(page.el("mic").attributes["aria-pressed"], "true");
  assert.equal(page.el("mic").attributes["aria-label"], "Microphone, on");
  assert.equal(page.el("mic").disabled, false);
  assert.equal(page.el("calibrate").disabled, false);
  FakeWorkletNode.pitch.hear(64);
  assert.equal(page.el("pitch").textContent, "E4");
});

test("a signed-in player's take from the phone is recorded from the start of the run and saved when the song ends", async () => {
  audio.currentTime = 0;
  await audio.fire("play");
  audio.paused = false;
  for (let t = 1; t < 7.5; t += 0.5) {
    audio.currentTime = t;
    FakeWorkletNode.pitch.hear([60, 64, 67, 72, 62, 65][Math.floor(t - 1)] ?? 60);
  }
  audio.currentTime = 7.5;
  await audio.fire("ended");
  await settle();
  assert.ok(requests.some((r) => r.url.startsWith("/api/v1/recordings?") && r.method === "POST"));
  assert.match(page.el("saved").textContent, /Your take was saved\.$/);
  assert.equal(page.el("results").hidden, false);
  assert.ok(requests.some((r) => r.url === "/api/v1/performances"));
});

test("a score the server refuses is reported where the result was to be", async () => {
  saveStatus = 500;
  await page.el("again").fire("click");
  await audio.fire("play");
  for (const t of [3.2, 3.3, 3.4, 3.5, 3.6]) { // sung through the third note (3 s to 3.8 s), not one instant of it
    audio.currentTime = t;
    FakeWorkletNode.pitch.hear(67);
  }
  await audio.fire("ended");
  await settle();
  assert.match(page.el("saved").textContent, /^Could not save the score \(500\)/);
  assert.equal(page.el("board-box").hidden, true);
});

test("a phone stream that cannot be listened to is explained", async () => {
  const before = FakeWorkletNode.all.length;
  FakeWorkletNode.refuseShifter = false;
  setGlobal("AudioWorkletNode", class {
    constructor() {
      throw new Error("no worklet");
    }
  });
  FakeSocket.last.receive({ type: "offer", description: { type: "offer", sdp: "y" } });
  await settle();
  FakePc.last.ontrack?.({ streams: [fakeStream(["audio"])] });
  await settle();
  assert.equal(page.el("status").textContent, "Phone microphone unavailable: no worklet");
  assert.equal(FakeWorkletNode.all.length, before);
});
