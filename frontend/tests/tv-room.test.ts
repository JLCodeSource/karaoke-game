// The TV's link to the night's room for the turn's player (tv-room.ts): the room client is the real one, on fake sockets.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchStub, reply } from "./helpers.ts";
import { fakeImpls, FakePc, FakeSocket, fakeStream, fakeTrack, streamOf } from "./fake-rtc.ts";
import { openRoomClient } from "../js/room-client.js";
import { createTvRoom, type LinkRequest } from "../js/tv-room.js";

const settle = () => new Promise((resolve) => setTimeout(resolve, 5));
let opened = 0;
const fetchImpl = fetchStub(() => {
  opened++;
  return reply({ room: `r${opened}`, player_token: "pk", join_url: "https://x/phone.html#room=r&token=ph", qr_svg: "<svg/>" });
});
const phone = { id: "a", name: "", account: false, mic: true, video: false };

const tvRoom = () => createTvRoom({ openClient: (options) => openRoomClient({ ...options, fetchImpl, origin: "https://x", makeStream: streamOf, ...fakeImpls }), makeStream: streamOf });

/** A turn's player: what it hears from its link. */
function player(extra: Partial<LinkRequest> = {}) {
  const heard: string[] = [];
  const streams: MediaStream[] = [];
  const request: LinkRequest = {
    onStream: (stream) => {
      streams.push(stream);
      heard.push(`stream ${stream.getTracks().map((t) => t.kind).join("+")}`);
    },
    onState: (state) => heard.push(state),
    onHealth: (health) => heard.push(health),
    ...extra,
  };
  return { request, heard, streams };
}

/** The phone joins the TV's socket and offers its call. */
async function join(): Promise<FakePc> {
  FakeSocket.last.receive({ type: "peer", state: "joined", seat: phone });
  FakeSocket.last.receive({ type: "offer", description: { type: "offer", sdp: "o" }, seat: "a" });
  await settle();
  return FakePc.last;
}

test("the player hears the phone join, send its sound and picture, and connect", async () => {
  const open = tvRoom();
  const one = player();
  const link = await open(one.request);
  assert.equal(link.joinUrl, "https://x/phone.html#room=r&token=ph");
  assert.equal(link.qrSvg, "<svg/>");
  await settle();
  const pc = await join();
  const media = fakeStream(["audio"]);
  pc.ontrack?.({ streams: [media] });
  media.addTrack(fakeTrack("video")); // the camera comes on
  media.emit("addtrack");
  pc.connect();
  assert.deepEqual(one.heard, ["waiting", "stream audio", "stream audio+video", "connected"]);
  assert.equal(one.streams[0], one.streams[1], "one stream, so the sound is not taken twice");
  assert.equal(await link.networkDelay(), 0.02);
});

test("the next turn's player of the same singer hears the phone at once, and the last player nothing more", async () => {
  const open = tvRoom();
  const one = player();
  const first = await open(one.request);
  await settle();
  const pc = await join();
  pc.ontrack?.({ streams: [fakeStream(["audio"])] });
  pc.connect();
  const socket = FakeSocket.last;
  const before = one.heard.length;
  const two = player({ room: first.room });
  await open(two.request);
  await settle();
  assert.deepEqual(two.heard, ["connected", "stream audio"]);
  assert.equal(FakeSocket.last, socket, "the same room, the same call");
  assert.equal(one.heard.length, before);
});

test("a new singer's player lets the last phone go, and hears nothing of it", async () => {
  const open = tvRoom();
  const first = await open(player().request);
  await settle();
  const pc = await join();
  const two = player({ room: first.room, release: true });
  await open(two.request);
  await settle();
  assert.equal(pc.closed, true);
  assert.match(FakeSocket.last.url, /release=1$/);
  assert.deepEqual(two.heard, []);
});

test("a phone that drops and comes back is told as reconnecting, then back", async () => {
  const open = tvRoom();
  const one = player();
  await open(one.request);
  await settle();
  (await join()).connect();
  one.heard.length = 0;
  FakeSocket.last.receive({ type: "peer", state: "left", seat: phone });
  (await join()).connect();
  assert.deepEqual(one.heard, ["reconnecting", "left", "waiting", "back", "connected"]);
});

test("recording is asked of the player and answered to the phone", async () => {
  const open = tvRoom();
  const asked: unknown[] = [];
  const link = await open(player({ onRecordingRequest: (request) => asked.push(request) }).request);
  await settle();
  await join();
  FakeSocket.last.receive({ type: "record", on: true, overlay: false, seat: "a" });
  await settle();
  assert.deepEqual(asked, [{ on: true, overlay: false }]);
  link.recordingState("on");
  assert.deepEqual(FakeSocket.last.sent.at(-1), { type: "record-state", state: "on", seat: "a" });
});

test("a player that asks for a fresh room gets one, and the old is left", async () => {
  const open = tvRoom();
  const first = await open(player().request);
  const socket = FakeSocket.last;
  first.stop();
  const second = await open(player().request);
  assert.notEqual(second.room.room, first.room.room);
  assert.equal(socket.closed, true);
});

test("a player whose page is gone does no harm", async () => {
  const open = tvRoom();
  await open(
    player({
      onState: () => {
        throw new Error("that page is gone");
      },
    }).request,
  );
  await settle();
  await assert.doesNotReject(join());
});
