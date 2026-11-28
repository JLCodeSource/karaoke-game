// Characterisation: a guest (nobody signed in) singing a real song with the pretend singer, and a browser with no
// pitch shifter: what happens to the score, and to a key change that cannot be made.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { FakeAudioContext, FakeWorkletNode, installAudio } from "./fake-audio.ts";
import { fakeStream } from "./fake-rtc.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer, manualIntervals, songPayload } from "./player-page.ts";

const player = installPlayer("?id=s1&fakemic=1");
const { page } = player;
manualTimers();
const singer = manualIntervals();
installAudio(fakeStream(["audio"]));
FakeWorkletNode.refuseShifter = true;
const posted: { url: string; body: string }[] = [];
let guestStatus = 200;
let name: string | null = " Cy ";
const prompts: string[] = [];
setGlobal("prompt", (message: string, initial: string) => {
  prompts.push(`${message} [${initial}]`);
  return name;
});
setGlobal(
  "fetch",
  fetchStub((url, init) => {
    if (init?.method === "POST") posted.push({ url, body: String(init.body ?? "") });
    if (url === "/songs/s1") return reply(songPayload({ vocal_audio_url: null }));
    if (url === "/api/v1/guest-performances") return reply({ claim_token: "ct" }, { status: guestStatus });
    if (url === "/api/v1/queue") return reply({ version: 1, turns: [] });
    return reply({}, { status: 401 });
  }),
);
await import("../js/app.js");
await settle();
const audio = page.el("audio");

/** Sing the whole song with the pretend singer, then let it end. */
async function sing(): Promise<void> {
  await audio.fire("play");
  for (let t = 1; t < 7.5; t += 0.1) {
    audio.currentTime = t;
    singer.tick();
  }
  audio.currentTime = 7.5;
  await audio.fire("ended");
  await settle();
}

test("a key change the browser cannot make says so, on the key buttons and on Play", async () => {
  await page.el("play").fire("click");
  assert.equal(FakeAudioContext.all.length, 1);
  await page.el("key-up").fire("click");
  await settle();
  assert.equal(page.el("status").textContent, "Key change unavailable: no AudioWorklet");
  assert.equal(page.el("key-value").textContent, "+1", "the notes moved anyway");
  page.el("status").textContent = "";
  await page.el("play").fire("click"); // paused is false after the first Play: this one pauses
  page.el("status").textContent = "";
  audio.paused = true;
  await page.el("play").fire("click");
  assert.equal(page.el("status").textContent, "Key change unavailable: no AudioWorklet");
  await page.el("key-down").fire("click");
  await settle();
});

test("a guest is asked for a name, and the score is kept under it", async () => {
  await sing();
  assert.equal(prompts[0], "Keep this score under a name (cancel to skip): []");
  const saved = posted.find((p) => p.url === "/api/v1/guest-performances");
  assert.equal(JSON.parse(saved?.body ?? "{}").name, "Cy");
  assert.equal(page.el("saved").textContent, "Saved as Cy: sign in later to claim your scores.");
  assert.equal(player.local.data.get("karaoke.guest-name"), "Cy");
});

test("the next time the name is offered again; a refusal by the server is shown", async () => {
  guestStatus = 500;
  await page.el("again").fire("click");
  await sing();
  assert.equal(prompts[1], "Keep this score under a name (cancel to skip): [Cy]");
  assert.match(page.el("saved").textContent, /^Could not|^Request|\(500\)/);
});

test("cancelling the name keeps nothing", async () => {
  name = null;
  const before = posted.length;
  await page.el("again").fire("click");
  await sing();
  assert.equal(posted.length, before);
  name = "   ";
  await page.el("again").fire("click");
  await sing();
  assert.equal(posted.length, before);
});

test("a run in which nothing was sung is still offered for saving (pinned as it is today: see the bug bead)", async () => {
  name = "Cy";
  guestStatus = 200;
  const before = prompts.length;
  await page.el("again").fire("click");
  await audio.fire("play");
  audio.currentTime = 0.5;
  await audio.fire("ended");
  await settle();
  assert.equal(page.el("results").hidden, false);
  assert.equal(prompts.length, before + 1, "notesDone counts every note once the whole song is summed, sung or not");
});
