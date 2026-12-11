// On the TV a phone's voice plays through the speakers, at the device's Voice level.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply, roomReply } from "./helpers.ts";
import { installAudio } from "./fake-audio.ts";
import { FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { installPlayer, songPayload } from "./player-page.ts";
import { controlMessage } from "../js/controls.js";
import { pushControl } from "../js/tv-bridge.js";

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

test("the phone's voice is turned up on the TV, and the level is remembered", async () => {
  FakeSocket.last.receive({ type: "offer", description: { type: "offer", sdp: "x" } });
  await settle();
  FakePc.last.ontrack?.({ streams: [fakeStream(["audio"])] });
  await settle();
  assert.equal(page.el("monitor-box").hidden, false);
  assert.equal(page.el("monitor-level").value, "0.7");
  assert.equal(pushControl(frame, controlMessage("voiceLevel", 0.9)), true);
  assert.equal(page.el("monitor-level").value, "0.9");
  assert.equal(player.local.getItem("voiceLevel"), "0.9");
});
