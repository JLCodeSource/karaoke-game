// The player in the TV's frame takes the shared controls from the TV page (controls.ts).
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply, roomReply } from "./helpers.ts";
import { FakePc, FakeSocket } from "./fake-rtc.ts";
import { installPlayer, songPayload } from "./player-page.ts";
import { controlMessage } from "../js/controls.js";
import { pushControl } from "../js/tv-bridge.js";

const player = installPlayer("?id=s1&tv=1&singer=Ann");
const { page } = player;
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

test("the TV page's controls move the player's song and its levels", async () => {
  const audio = page.el("audio");
  audio.currentTime = 20;
  assert.equal(pushControl(frame, controlMessage("back5")), true);
  assert.equal(audio.currentTime, 15);
  assert.equal(pushControl(frame, controlMessage("backingLevel", 0.25)), true);
  assert.equal(page.el("music-level").value, "0.25");
  assert.equal(pushControl(frame, controlMessage("scene", "nowhere")), false);
});

test("a frame that is not a player takes no control", () => {
  assert.equal(pushControl(null, controlMessage("play")), false);
  assert.equal(pushControl({}, controlMessage("play")), false);
});
