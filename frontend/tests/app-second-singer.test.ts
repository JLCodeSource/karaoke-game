// On the TV a second singer, handed over by the TV page, is drawn and scored beside the first.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply, roomReply } from "./helpers.ts";
import { FakeWorkletNode, installAudio } from "./fake-audio.ts";
import { FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { installPlayer, songPayload } from "./player-page.ts";
import { pushSecondSinger } from "../js/tv-bridge.js";

const player = installPlayer("?id=s1&tv=1&singer=Ann");
const { page } = player;
setGlobal("window", { ...(globalThis as unknown as { window: object }).window, parent: { postMessage() {} } });
installAudio(null);
setGlobal("WebSocket", FakeSocket);
setGlobal("RTCPeerConnection", FakePc);
setGlobal("MediaStream", class {});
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

/** The second singer's phone reports the melody as the song goes by. */
async function sing(): Promise<void> {
  await audio.fire("play");
  for (let t = 1; t < 7.5; t += 0.05) {
    audio.currentTime = t;
    FakeWorkletNode.pitch.hear([60, 64, 67, 72, 62, 65][Math.floor(t - 1)] ?? null);
    player.frame();
  }
}

test("their score shows while they sing, and in the results", async () => {
  assert.equal(pushSecondSinger(frame, { name: "Bo", audio: fakeStream(["audio"]) as unknown as MediaStream, delay: 0 }), true);
  await settle();
  await sing();
  assert.equal(page.el("second-score").hidden, false);
  assert.match(page.el("second-score").textContent, /^Bo \d+$/);
  assert.ok(player.canvasCalls.includes("stroke"), "their line is on the roll");
  audio.paused = true;
  await audio.fire("ended");
  assert.equal(page.el("results").hidden, false);
  assert.match(page.el("second-result").textContent, /^Bo: [1-9]\d*$/);
});

test("with the second singer gone, their score goes too", async () => {
  pushSecondSinger(frame, null);
  await settle();
  player.frame();
  await audio.fire("play");
  player.frame();
  assert.equal(page.el("second-score").hidden, true);
});
