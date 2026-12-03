// A new singer's turn on the TV: the player joins the night's room asking the server to release the last singer's
// phone, and that phone is told its turn is over rather than that something broke.
import { test } from "node:test";
import assert from "node:assert/strict";
import { FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { joinAsPhone, openPhoneLink, type PhoneRoom, type PhoneState } from "../js/phone.js";

const impls = { WebSocketImpl: FakeSocket as unknown as typeof WebSocket, RTCPeerConnectionImpl: FakePc as unknown as typeof RTCPeerConnection };
const night: PhoneRoom = { room: "r9", playerToken: "pk", joinUrl: "https://x/phone.html#room=r9&token=ph", qrSvg: "<svg/>" };

test("a player for a new singer joins the night's room asking for the last singer's phone to be released", async () => {
  const link = await openPhoneLink({ ...impls, room: night, release: true, origin: "https://x", onState() {}, onStream() {} });
  assert.equal(FakeSocket.last.url, "wss://x/api/v1/phone/rooms/r9/ws?role=player&token=pk&release=1");
  link.stop();
  const same = await openPhoneLink({ ...impls, room: night, release: false, origin: "https://x", onState() {}, onStream() {} });
  assert.equal(FakeSocket.last.url, "wss://x/api/v1/phone/rooms/r9/ws?role=player&token=pk");
  same.stop();
});

test("phone: released for the next singer is said as such, not as a lost connection", async () => {
  const states: PhoneState[] = [];
  const mediaDevices = { getUserMedia: async () => fakeStream(["audio"]) } as unknown as MediaDevices;
  await joinAsPhone({ ...impls, room: "r9", token: "ph", origin: "https://x", onState: (s) => states.push(s), mediaDevices, storage: null });
  FakeSocket.last.onclose?.({ code: 4410 });
  assert.deepEqual(states, ["waiting", "released"]);
});
