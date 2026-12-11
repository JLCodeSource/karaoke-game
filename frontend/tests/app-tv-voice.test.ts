// On the TV a phone's voice plays through the speakers, at the device's Voice level.
import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { installTvPlayer } from "./player-page.ts";
import { controlMessage } from "../js/controls.js";
import { pushControl } from "../js/tv-bridge.js";

const player = installTvPlayer();
const { page } = player;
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
