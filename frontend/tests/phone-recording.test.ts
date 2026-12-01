// Recording the performance is the singer's say-so, from their phone: "record" goes to the player, which answers with
// "record-state" so the phone can show whether it is on. The phone starts every performance with it off.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchStub, reply } from "./helpers.ts";
import { FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { joinAsPhone, openPhoneLink, type RecordingRequest, type RecordingState } from "../js/phone.js";

const impls = { WebSocketImpl: FakeSocket as unknown as typeof WebSocket, RTCPeerConnectionImpl: FakePc as unknown as typeof RTCPeerConnection };
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
const room = { room: "r", player_token: "t", join_url: "https://x/phone.html#room=r&token=p", qr_svg: "<svg/>" };

async function player() {
  const requests: RecordingRequest[] = [];
  const link = await openPhoneLink({ onStream() {}, onState() {}, onRecordingRequest: (r) => void requests.push(r), fetchImpl: fetchStub(() => reply(room)), origin: "https://x", ...impls });
  return { link, requests, socket: FakeSocket.last };
}

async function phone() {
  const states: RecordingState[] = [];
  const mediaDevices = { getUserMedia: async () => fakeStream(["audio"]) } as unknown as MediaDevices;
  const session = await joinAsPhone({ room: "r", token: "t", origin: "https://x", mediaDevices, onState() {}, onRecording: (s) => void states.push(s), ...impls });
  return { session, states, socket: FakeSocket.last };
}

test("the player hears the singer's request, and only a well-formed one", async () => {
  const { requests, socket } = await player();
  socket.receive({ type: "record", on: true, overlay: true });
  socket.receive({ type: "record", on: false, overlay: false });
  socket.receive({ type: "record", on: "yes", overlay: 1 });
  socket.receive({ type: "record" });
  await settle();
  assert.deepEqual(requests, [
    { on: true, overlay: true },
    { on: false, overlay: false },
  ]);
});

test("the player tells the phone where recording stands", async () => {
  const { link, socket } = await player();
  link.recordingState("needs-account");
  assert.deepEqual(socket.sent.at(-1), { type: "record-state", state: "needs-account" });
});

test("the phone asks to record, with or without the lyrics and score, and withdraws", async () => {
  const { session, socket } = await phone();
  session.setRecording(true, true);
  assert.deepEqual(socket.sent.at(-1), { type: "record", on: true, overlay: true });
  session.setRecording(true);
  assert.deepEqual(socket.sent.at(-1), { type: "record", on: true, overlay: false }, "a plain camera picture unless asked");
  session.setRecording(false);
  assert.deepEqual(socket.sent.at(-1), { type: "record", on: false, overlay: false });
});

test("the phone shows what the player says, ignores what it cannot read, and starts over when the player comes or goes", async () => {
  const { states, socket } = await phone();
  socket.receive({ type: "record-state", state: "on" });
  socket.receive({ type: "record-state", state: "needs-account" });
  socket.receive({ type: "record-state", state: "maybe" });
  assert.deepEqual(states, ["on", "needs-account"]);
  socket.receive({ type: "peer", state: "left" });
  socket.receive({ type: "peer", state: "joined" });
  await settle();
  assert.deepEqual(states, ["on", "needs-account", "off", "off"], "a reloaded player knows nothing of an earlier say-so");
});
