// The player's phone box passes the singer's request to the TV page and the answer back to the phone; a player that is
// not on a TV (no page to record) answers that nothing is recorded.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal } from "./fake-dom.ts";
import { FakePc, FakeSocket, streamOf } from "./fake-rtc.ts";
import { fetchStub, reply } from "./helpers.ts";
import { setupPhoneBox } from "../js/phone-box.js";
import { RECORDING_STATE_HOOK } from "../js/tv-bridge.js";
import type { RecordingRequest, RecordingState } from "../js/phone.js";

const page = installPage(["phone", "phone-status", "phone-video", "phone-qr", "phone-link", "phone-box", "status"], { phone: "button", "phone-video": "video" });
const win: Record<string, unknown> = {};
setGlobal("window", win);
setGlobal("WebSocket", FakeSocket);
setGlobal("RTCPeerConnection", FakePc);
setGlobal("location", { origin: "https://game.test", search: "" });
setGlobal("fetch", fetchStub(() => reply({ room: "r1", player_token: "tk", join_url: "https://game.test/phone.html#room=r1&token=pt", qr_svg: "<svg/>" })));

const asked: RecordingRequest[] = [];
let answer: RecordingState = "on";
setupPhoneBox(() => {}, { publishVideo: () => {}, makeStream: streamOf, requestRecording: async (r) => (asked.push(r), answer) });
await page.el("phone").fire("click");
const socket = FakeSocket.last;
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

test("the singer's request goes to the TV page and its answer back to the phone", async () => {
  socket.receive({ type: "record", on: true, overlay: true });
  await settle();
  assert.deepEqual(asked, [{ on: true, overlay: true }]);
  assert.deepEqual(socket.sent.at(-1), { type: "record-state", state: "on" });
  answer = "needs-account";
  socket.receive({ type: "record", on: true, overlay: false });
  await settle();
  assert.deepEqual(socket.sent.at(-1), { type: "record-state", state: "needs-account" });
});

test("the TV page can tell the phone later where recording stands (the performance ended)", () => {
  const hook = win[RECORDING_STATE_HOOK] as (state: RecordingState) => void;
  hook("off");
  assert.deepEqual(socket.sent.at(-1), { type: "record-state", state: "off" });
});

test("a player that cannot ask the TV page answers that nothing is recorded", async () => {
  const lone = installPage(["phone", "phone-status", "phone-video", "phone-qr", "phone-link", "phone-box", "status"], { phone: "button", "phone-video": "video" });
  setupPhoneBox(() => {}, { publishVideo: () => {}, makeStream: streamOf });
  await lone.el("phone").fire("click");
  FakeSocket.last.receive({ type: "record", on: true, overlay: false });
  await settle();
  assert.deepEqual(FakeSocket.last.sent.at(-1), { type: "record-state", state: "off" });
});
