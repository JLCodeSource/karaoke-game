// The phone's camera: off when it joins, switched on, flipped and off again while the microphone stays connected, and
// the player answering each new offer on the connection it already has.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchStub, reply } from "./helpers.ts";
import { FakePc, FakeSocket, fakeStream, fakeTrack } from "./fake-rtc.ts";
import { joinAsPhone, openPhoneLink } from "../js/phone.js";

const impls = { WebSocketImpl: FakeSocket as unknown as typeof WebSocket, RTCPeerConnectionImpl: FakePc as unknown as typeof RTCPeerConnection };
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

/** A phone that has joined, and a player that has come into the room: one peer connection offered. */
async function joined(getUserMedia: (c: MediaStreamConstraints) => Promise<MediaStream>) {
  const mic = fakeStream(["audio"]);
  const asked: MediaStreamConstraints[] = [];
  const mediaDevices = {
    getUserMedia: (c: MediaStreamConstraints) => (asked.push(c), c.audio ? Promise.resolve(mic) : getUserMedia(c)),
  } as unknown as MediaDevices;
  const phone = await joinAsPhone({ room: "r", token: "t", video: false, origin: "https://x", mediaDevices, onState: () => {}, ...impls });
  const socket = FakeSocket.last;
  socket.receive({ type: "peer", state: "joined" });
  await settle();
  return { phone, mic, asked, socket, pc: FakePc.last };
}
const offers = (socket: FakeSocket) => socket.sent.filter((m) => (m as { type: string }).type === "offer");

test("the camera is off until the singer turns it on: only the microphone is sent", async () => {
  const { asked, pc, socket } = await joined(async () => fakeStream(["video"]));
  assert.deepEqual(asked[0]?.video, false);
  assert.equal(pc.tracks.length, 1);
  assert.equal(offers(socket).length, 1);
});

test("turning the camera on asks for a front or back camera, adds it to the same connection and offers again", async () => {
  const cam = fakeStream(["video"]);
  const { phone, mic, asked, pc, socket } = await joined(async () => cam);
  const connections = FakePc.all.length;
  await phone.setCamera(true, "environment");
  assert.deepEqual(asked[1], { audio: false, video: { facingMode: { ideal: "environment" }, width: { ideal: 640 } } });
  assert.equal(FakePc.all.length, connections, "no new connection: the microphone is not interrupted");
  assert.equal(pc.tracks.length, 2);
  assert.equal(mic.getVideoTracks().length, 1);
  assert.equal(offers(socket).length, 2);
});

test("flipping the camera replaces its track and stops the old one", async () => {
  const front = fakeTrack("video");
  const back = fakeTrack("video");
  const queue = [front, back];
  const { phone, mic, pc } = await joined(async () => ({ getVideoTracks: () => [queue.shift()] }) as unknown as MediaStream);
  await phone.setCamera(true, "user");
  await phone.setCamera(true, "environment");
  assert.equal(front.stops, 1);
  assert.equal(back.stops, 0);
  assert.deepEqual(mic.getVideoTracks(), [back]);
  assert.equal(pc.tracks.filter((t) => (t as MediaStreamTrack).kind === "video").length, 1);
});

test("turning the camera off stops it, removes it from the connection and offers again", async () => {
  const track = fakeTrack("video");
  const { phone, mic, pc, socket } = await joined(async () => ({ getVideoTracks: () => [track] }) as unknown as MediaStream);
  await phone.setCamera(true);
  await phone.setCamera(false);
  assert.equal(track.stops, 1);
  assert.equal(mic.getVideoTracks().length, 0);
  assert.equal(pc.tracks.length, 1, "the microphone stays");
  assert.equal(offers(socket).length, 3);
  await phone.setCamera(false); // already off: nothing to send
  assert.equal(offers(socket).length, 3);
});

test("a camera that cannot start leaves the call as it was", async () => {
  const { phone, mic, pc, socket } = await joined(async () => {
    throw new Error("Permission denied");
  });
  await assert.rejects(phone.setCamera(true), /Permission denied/);
  assert.equal(mic.getVideoTracks().length, 0);
  assert.equal(pc.tracks.length, 1);
  assert.equal(offers(socket).length, 1);
});

test("a camera chosen before the player is there goes out with the first offer", async () => {
  const track = fakeTrack("video");
  const mic = fakeStream(["audio"]);
  const mediaDevices = { getUserMedia: async (c: MediaStreamConstraints) => (c.audio ? mic : ({ getVideoTracks: () => [track] } as unknown as MediaStream)) } as unknown as MediaDevices;
  const phone = await joinAsPhone({ room: "r", token: "t", video: false, origin: "https://x", mediaDevices, onState: () => {}, ...impls });
  await phone.setCamera(true);
  assert.equal(offers(FakeSocket.last).length, 0);
  FakeSocket.last.receive({ type: "peer", state: "joined" });
  await settle();
  assert.deepEqual(FakePc.last.tracks.map((t) => (t as MediaStreamTrack).kind), ["audio", "video"]);
  phone.stop();
  assert.equal(track.stops, 1, "stopping the phone stops the camera");
});

test("the player answers a second offer on the connection it has, and starts afresh when the phone comes back", async () => {
  const fetchImpl = fetchStub(() => reply({ room: "r", player_token: "p", join_url: "https://x/phone.html#room=r&token=t", qr_svg: "<svg/>" }));
  const streams: unknown[] = [];
  const link = await openPhoneLink({ fetchImpl, origin: "https://x", onStream: (s) => void streams.push(s), onState: () => {}, ...impls });
  const socket = FakeSocket.last;
  const before = FakePc.all.length;
  socket.receive({ type: "offer", description: { type: "offer", sdp: "1" } });
  await settle();
  const pc = FakePc.last;
  socket.receive({ type: "offer", description: { type: "offer", sdp: "2" } });
  await settle();
  assert.equal(FakePc.all.length, before + 1);
  assert.equal(pc.closed, false);
  assert.deepEqual(pc.remote, { type: "offer", sdp: "2" });
  assert.equal(socket.sent.filter((m) => (m as { type: string }).type === "answer").length, 2);
  socket.receive({ type: "peer", state: "joined" }); // the phone page was reloaded: its offer is for a new connection
  socket.receive({ type: "offer", description: { type: "offer", sdp: "3" } });
  await settle();
  assert.equal(pc.closed, true);
  assert.equal(FakePc.all.length, before + 2);
  link.stop();
});
