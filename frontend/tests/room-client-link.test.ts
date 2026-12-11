// The player's end of a room with several phones: a seat and a call for each.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchStub, reply } from "./helpers.ts";
import { fakeImpls, FakePc, FakeSocket, fakeStream, streamOf } from "./fake-rtc.ts";
import { openRoomClient, type SeatEvent } from "../js/room-client.js";

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
const fetchImpl = fetchStub(() => reply({ room: "r1", player_token: "pk", join_url: "https://x/phone.html#room=r1&token=ph", qr_svg: "<svg/>" }));
const info = (id: string, name = "", mic = true) => ({ id, name, account: false, mic, video: false });

async function opened() {
  const client = await openRoomClient({ fetchImpl, origin: "https://x", makeStream: streamOf, ...fakeImpls });
  const socket = FakeSocket.last;
  const events: SeatEvent[] = [];
  client.subscribe((event) => events.push(event));
  const seen = () => events.splice(0).map((e) => `${e.type} ${e.seat.id}`);
  /** A phone comes in and offers its call; returns the player's end of it. */
  const join = async (id: string, name = ""): Promise<FakePc> => {
    socket.receive({ type: "peer", state: "joined", seat: info(id, name) });
    socket.receive({ type: "offer", description: { type: "offer", sdp: id }, seat: id });
    await settle();
    return FakePc.last;
  };
  return { client, socket, join, seen };
}

test("the client opens a room and listens as its player, with nobody in it yet", async () => {
  const { client, socket } = await opened();
  assert.match(socket.url, /\/rooms\/r1\/ws\?role=player&token=pk$/);
  assert.equal(client.room.joinUrl, "https://x/phone.html#room=r1&token=ph");
  assert.deepEqual(client.seats(), []);
  client.stop();
});

test("each phone gets a seat and its own call, answered to that seat", async () => {
  const { client, socket, join, seen } = await opened();
  const one = await join("a", "Ann");
  const two = await join("b", "Bob");
  assert.notEqual(one, two);
  assert.deepEqual(client.seats().map((s) => [s.id, s.name, s.mic]), [["a", "Ann", true], ["b", "Bob", true]]);
  assert.deepEqual(socket.sent.map((m) => (m as { seat: string }).seat), ["a", "b"]);
  assert.deepEqual(seen(), ["seat-joined a", "seat-joined b"]);
  one.onicecandidate?.({ candidate: "c" });
  socket.receive({ type: "candidate", candidate: "d", seat: "b" });
  await settle();
  assert.deepEqual(socket.sent.at(-1), { type: "candidate", candidate: "c", seat: "a" });
  assert.deepEqual([one.candidates, two.candidates], [[], ["d"]]);
  client.stop();
  assert.deepEqual([one.closed, two.closed, socket.closed], [true, true, true]);
});

test("a seat's sound and picture arrive apart, and the picture goes when the camera does", async () => {
  const { client, join, seen } = await opened();
  const pc = await join("a");
  seen();
  const media = fakeStream(["audio", "video"]);
  pc.ontrack?.({ streams: [media] });
  const [seat] = client.seats();
  assert.deepEqual(seat?.audio?.getTracks().map((t) => t.kind), ["audio"]);
  assert.deepEqual(seat?.camera?.getTracks().map((t) => t.kind), ["video"]);
  const heard = seat?.audio;
  media.removeTrack(media.getVideoTracks()[0] as MediaStreamTrack);
  media.emit("removetrack");
  assert.equal(seat?.camera, null);
  assert.equal(seat?.audio, heard, "the same sound: scoring is not restarted");
  assert.deepEqual(seen(), ["seat-changed a", "seat-changed a"]);
  client.stop();
});

test("a seat's own changes are heard, and a phone that leaves takes only its call", async () => {
  const { client, socket, join, seen } = await opened();
  const one = await join("a");
  const two = await join("b");
  seen();
  socket.receive({ type: "seat", seat: { ...info("a", "Ann", false), video: true } });
  assert.deepEqual(client.seats().map((s) => [s.name, s.mic, s.video])[0], ["Ann", false, true]);
  socket.receive({ type: "peer", state: "left", seat: info("a") });
  assert.deepEqual(client.seats().map((s) => s.id), ["b"]);
  assert.deepEqual([one.closed, two.closed], [true, false]);
  assert.deepEqual(seen(), ["seat-changed a", "seat-left a"]);
  client.stop();
});

test("recording is asked and answered seat by seat, and each seat has its own delay", async () => {
  const { client, socket, join } = await opened();
  await join("a");
  const asked: unknown[] = [];
  client.onRecordingRequest((id, request) => asked.push([id, request]));
  socket.receive({ type: "record", on: true, overlay: false, seat: "a" });
  await settle();
  assert.deepEqual(asked, [["a", { on: true, overlay: false }]]);
  client.recordingState("a", "on");
  assert.deepEqual(socket.sent.at(-1), { type: "record-state", state: "on", seat: "a" });
  assert.equal(await client.networkDelay("a"), 0.02);
  assert.equal(await client.networkDelay("nobody"), 0);
  client.stop();
});

test("a dropped player connection empties the seats and is opened again", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const closes: number[] = [];
  const client = await openRoomClient({ fetchImpl, origin: "https://x", makeStream: streamOf, onClosed: (code) => closes.push(code), ...fakeImpls });
  const socket = FakeSocket.last;
  socket.receive({ type: "peer", state: "joined", seat: info("a") });
  socket.onclose?.({ code: 1006 });
  assert.deepEqual(client.seats(), []);
  assert.deepEqual(closes, [1006]);
  t.mock.timers.tick(1000);
  assert.notEqual(FakeSocket.last, socket);
  FakeSocket.last.onclose?.({ code: 4404 });
  const last = FakeSocket.last;
  t.mock.timers.tick(60_000);
  assert.equal(FakeSocket.last, last, "an ended room is not joined again");
  client.stop();
});

test("a seat whose call connects is heard of", async () => {
  const { client, join, seen } = await opened();
  const pc = await join("a");
  seen();
  pc.connect();
  assert.deepEqual(seen(), ["seat-connected a"]);
  client.stop();
});

test("releasing lets the phones go: the player joins again saying so, once", async () => {
  const { client, socket, join, seen } = await opened();
  const pc = await join("a");
  seen();
  client.release();
  await settle();
  assert.equal(socket.closed, true);
  assert.equal(pc.closed, true);
  assert.deepEqual(client.seats(), []);
  assert.deepEqual(seen(), ["seat-left a"]);
  assert.notEqual(FakeSocket.last, socket);
  assert.match(FakeSocket.last.url, /[?&]release=1$/);
  const count = FakeSocket.all.length;
  await settle();
  assert.equal(FakeSocket.all.length, count, "the closed socket is not opened again");
  client.stop();
});
