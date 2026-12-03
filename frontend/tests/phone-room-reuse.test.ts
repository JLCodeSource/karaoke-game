// A TV night keeps one phone room: each turn's player joins the room the night already has, rather than opening another.
import { test } from "node:test";
import assert from "node:assert/strict";
import { FakePc, FakeSocket } from "./fake-rtc.ts";
import { fetchStub, reply } from "./helpers.ts";
import { openPhoneLink, type PhoneRoom } from "../js/phone.js";

const impls = { WebSocketImpl: FakeSocket as unknown as typeof WebSocket, RTCPeerConnectionImpl: FakePc as unknown as typeof RTCPeerConnection };
const night: PhoneRoom = { room: "r9", playerToken: "pk", joinUrl: "https://x/phone.html#room=r9&token=ph", qrSvg: "<svg/>" };

test("a link given the night's room joins it as the player, and opens no other", async () => {
  const opened: string[] = [];
  const fetchImpl = fetchStub((url) => {
    opened.push(url);
    return reply({}, { status: 500 });
  });
  const link = await openPhoneLink({ ...impls, room: night, fetchImpl, origin: "https://x", onState() {}, onStream() {} });
  assert.deepEqual(opened, []);
  assert.equal(FakeSocket.last.url, "wss://x/api/v1/phone/rooms/r9/ws?role=player&token=pk");
  assert.equal(link.joinUrl, night.joinUrl);
  assert.equal(link.qrSvg, night.qrSvg);
  assert.deepEqual(link.room, night);
  link.stop();
});

test("a link that opens a room says which, for the next turn to join", async () => {
  const fetchImpl = fetchStub(() => reply({ room: "r1", player_token: "p", join_url: "https://x/phone.html#room=r1&token=t", qr_svg: "<svg id=q/>" }));
  const link = await openPhoneLink({ ...impls, fetchImpl, origin: "https://x", onState() {}, onStream() {} });
  assert.deepEqual(link.room, { room: "r1", playerToken: "p", joinUrl: "https://x/phone.html#room=r1&token=t", qrSvg: "<svg id=q/>" });
  link.stop();
});
