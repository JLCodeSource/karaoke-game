import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { fetchStub, reply } from "./helpers.ts";
import { delayFromStats, joinAsPhone, openPhoneLink, type LinkState, type PhoneState } from "../js/phone.js";

const impls = { WebSocketImpl: FakeSocket as unknown as typeof WebSocket, RTCPeerConnectionImpl: FakePc as unknown as typeof RTCPeerConnection };
const room = fetchStub(() => reply({ room: "r", player_token: "t", join_url: "https://x/phone.html#room=r&token=p", qr_svg: "<svg/>" }));

async function player() {
  const states: LinkState[] = [];
  const streams: unknown[] = [];
  const link = await openPhoneLink({ ...impls, fetchImpl: room, origin: "https://x", onState: (s) => states.push(s), onStream: (s) => streams.push(s) });
  const socket = FakeSocket.last;
  const offer = async () => {
    socket.receive({ type: "offer", description: { type: "offer", sdp: "o" } });
    await settle();
    return FakePc.last;
  };
  return { link, states, streams, socket, offer };
}

test("player: messages that are not text are ignored, and a candidate before any offer has nowhere to go", async () => {
  const { socket, states } = await player();
  socket.onmessage({ data: new ArrayBuffer(1) });
  socket.receive({ type: "candidate", candidate: { candidate: "c" } });
  await settle();
  assert.deepEqual(states, ["waiting"]);
});

test("player: an offer is answered, candidates flow both ways, a new offer renegotiates it, and a returning phone replaces it", async () => {
  const { socket, offer, streams, states } = await player();
  const first = await offer();
  assert.deepEqual(socket.sent.at(-1), { type: "answer", description: { type: "answer", sdp: "a" } });
  first.onicecandidate?.({ candidate: { candidate: "mine" } });
  first.onicecandidate?.({ candidate: null });
  assert.deepEqual(socket.sent.at(-1), { type: "candidate", candidate: { candidate: "mine" } });
  assert.equal(socket.sent.length, 2);
  socket.receive({ type: "candidate", candidate: { candidate: "theirs" } });
  await settle();
  assert.deepEqual(first.candidates, [{ candidate: "theirs" }]);
  first.ontrack?.({ streams: [] }); // a track with no stream is skipped
  first.ontrack?.({ streams: ["s"] });
  assert.deepEqual(streams, ["s"]);
  first.connectionState = "connecting";
  first.onconnectionstatechange?.();
  assert.deepEqual(states, ["waiting"]);
  first.connect();
  assert.deepEqual(states, ["waiting", "connected"]);
  assert.equal((await offer()), first, "a second offer (the camera switched on) is answered on the same connection");
  assert.equal(first.closed, false);
  socket.receive({ type: "peer", state: "joined" });
  assert.deepEqual(states.at(-1), "waiting");
  assert.equal(first.closed, true);
  const second = await offer();
  assert.notEqual(first, second);
});

test("player: the network delay is half the round trip, zero with no connection; stop closes everything", async () => {
  const { link, socket, offer } = await player();
  assert.equal(await link.networkDelay(), 0);
  link.stop(); // nothing connected yet
  assert.equal(socket.closed, true);
  const again = await player();
  const pc = await again.offer();
  assert.ok(Math.abs((await again.link.networkDelay()) - 0.02) < 1e-9);
  again.link.stop();
  assert.equal(pc.closed, true);
  void offer;
});

async function phone(video = false) {
  const states: PhoneState[] = [];
  const stream = fakeStream(video ? ["audio", "video"] : ["audio"]);
  const wanted: unknown[] = [];
  const session = await joinAsPhone({ ...impls, room: "r", token: "t", video, origin: "http://x", onState: (s) => states.push(s), mediaDevices: { getUserMedia: async (c: unknown) => (wanted.push(c), stream) } as unknown as MediaDevices });
  return { session, states, stream, wanted, socket: FakeSocket.last };
}

test("phone: it offers its tracks whenever the player joins, and replaces its connection when the player returns", async () => {
  const { states, socket, stream, wanted } = await phone(true);
  assert.deepEqual(wanted[0], { audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false }, video: { facingMode: "user", width: { ideal: 640 } } });
  assert.match(socket.url, /^ws:\/\/x\/api\/v1\/phone\/rooms\/r\/ws\?role=phone&token=t$/);
  assert.deepEqual(states, ["waiting"]);
  socket.receive({ type: "peer", state: "joined" });
  await settle();
  const first = FakePc.last;
  assert.equal(first.tracks.length, 2);
  assert.deepEqual(socket.sent.at(-1), { type: "offer", description: { type: "offer", sdp: "o" } });
  first.onicecandidate?.({ candidate: { candidate: "c" } });
  first.onicecandidate?.({ candidate: null });
  assert.equal(socket.sent.length, 2);
  first.connectionState = "checking";
  first.onconnectionstatechange?.();
  first.connect();
  assert.deepEqual(states, ["waiting", "connected"]);
  socket.receive({ type: "answer", description: { type: "answer", sdp: "x" } });
  socket.receive({ type: "candidate", candidate: { candidate: "theirs" } });
  await settle();
  assert.deepEqual(first.remote, { type: "answer", sdp: "x" });
  assert.deepEqual(first.candidates, [{ candidate: "theirs" }]);
  socket.receive({ type: "peer", state: "left" });
  assert.equal(states.at(-1), "left");
  socket.receive({ type: "peer", state: "joined" });
  await settle();
  assert.equal(first.closed, true);
  void stream;
});

test("phone: an answer or candidate before it has offered is ignored; the offer type is not an answer", async () => {
  const { socket } = await phone();
  socket.receive({ type: "answer", description: { type: "answer", sdp: "x" } });
  socket.receive({ type: "candidate", candidate: { candidate: "c" } });
  socket.receive({ type: "offer", description: { type: "offer", sdp: "x" } });
  await settle();
  assert.equal(FakePc.all.at(-1)?.remote, null);
});

test("phone: a closed socket is 'refused' for the server's expiry codes and 'closed' otherwise", async () => {
  for (const [code, state] of [[4401, "refused"], [4404, "refused"], [1006, "closed"]] as const) {
    const { states, socket } = await phone();
    socket.onclose?.({ code });
    assert.equal(states.at(-1), state);
  }
});

test("phone: stop closes the connection, the socket and the tracks (or just the socket and tracks before any offer)", async () => {
  const idle = await phone();
  idle.session.stop();
  assert.equal(idle.socket.closed, true);
  assert.equal(idle.stream.stopped, 1);
  const busy = await phone();
  busy.socket.receive({ type: "peer", state: "joined" });
  await settle();
  busy.session.stop();
  assert.equal(FakePc.last.closed, true);
});

test("stats with no audio jitter data or a missing delay count as no buffering", () => {
  assert.equal(delayFromStats([{ type: "inbound-rtp", kind: "audio", jitterBufferEmittedCount: 4 }]), 0);
  assert.equal(delayFromStats([{ type: "inbound-rtp", kind: "audio", jitterBufferDelay: 3 }]), 0);
  assert.equal(delayFromStats([{ type: "candidate-pair", nominated: false, currentRoundTripTime: 1 }, { type: "candidate-pair", nominated: true }]), 0);
});
