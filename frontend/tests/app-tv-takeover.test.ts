// On the TV, a turn another phone takes over starts the new singer's score from nothing, in the same song.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply, roomReply } from "./helpers.ts";
import { FakePc, FakeSocket } from "./fake-rtc.ts";
import { installPlayer, manualIntervals, songPayload } from "./player-page.ts";
import { pushNewSinger } from "../js/tv-bridge.js";

const player = installPlayer("?id=s1&tv=1&fakemic=1&singer=Ann");
const { page } = player;
const singer = manualIntervals();
setGlobal("window", { ...(globalThis as unknown as { window: object }).window, parent: { postMessage() {} } });
setGlobal("navigator", {});
setGlobal("WebSocket", FakeSocket);
setGlobal("RTCPeerConnection", FakePc);
setGlobal(
  "fetch",
  fetchStub((url) => {
    if (url === "/songs/s1") return reply(songPayload());
    if (url === "/api/v1/phone/rooms") return roomReply();
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();
const frame = (globalThis as unknown as { window: object }).window;
const audio = page.el("audio");

test("a new singer's score starts from nothing, and the song carries on", async () => {
  await audio.fire("play");
  for (let t = 1.0; t < 7.5; t += 0.1) {
    audio.currentTime = t;
    singer.tick();
    player.frame();
  }
  assert.ok(Number(page.el("score").textContent) > 50, `Ann has scored: ${page.el("score").textContent}`);
  audio.currentTime = 7.5;
  assert.equal(pushNewSinger(frame, "Bo"), true);
  player.frame();
  assert.equal(page.el("score").textContent, "0", "Bo starts from nothing");
  assert.equal(audio.currentTime, 7.5, "the song was not restarted");
  assert.equal(page.el("title").textContent, "Bo singing Invented Song - Nobody");
});

test("a frame that is not a player is told nothing", () => {
  assert.equal(pushNewSinger(null, "Bo"), false);
  assert.equal(pushNewSinger({}, "Bo"), false);
});
