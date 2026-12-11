// The player's end of a phone link notices media that stops, asks the phone to start the call again, and says when it is
// back. Its own socket to the server is opened again when it drops.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, settle } from "./fake-dom.ts";
import { fakeImpls, FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { CLOSE_NO_ROOM, openPhoneLink, type LinkHealth } from "../js/phone.js";
import { CHECK_MS, STALL_MS } from "../js/stall.js";

const timers = manualTimers();
const room = { room: "r", playerToken: "p", joinUrl: "https://192.0.2.10/phone.html#room=r&token=t", qrSvg: "<svg/>" };
let now = 0;

async function connected() {
  await timers.run();
  now = 0;
  const health: LinkHealth[] = [];
  const link = await openPhoneLink({ ...fakeImpls, room, release: true, origin: "https://192.0.2.10", onStream: () => {}, onState: () => {}, onHealth: (h) => health.push(h), now: () => now });
  const socket = FakeSocket.last;
  socket.receive({ type: "peer", state: "joined" });
  socket.receive({ type: "offer", description: { type: "offer" }, fresh: true });
  await settle();
  const pc = FakePc.last;
  pc.ontrack?.({ streams: [fakeStream(["audio", "video"])] });
  pc.connect();
  return { link, socket, pc, health };
}

/** `seconds` ticks of the link's watch, the phone's counters at `at(tick)`. */
async function play(pc: FakePc, seconds: number, at: (tick: number) => { audio: number; video: number }): Promise<void> {
  for (let tick = 1; tick <= seconds; tick++) {
    const { audio, video } = at(tick);
    pc.stats = [
      { type: "inbound-rtp", kind: "audio", packetsReceived: audio },
      { type: "inbound-rtp", kind: "video", framesDecoded: video },
    ];
    now += CHECK_MS;
    await timers.run();
    await settle();
  }
}

const asked = (socket: FakeSocket, type: string): number => socket.sent.filter((m) => (m as { type: string }).type === type).length;

test("media that keeps moving says nothing", async () => {
  const { pc, socket, health, link } = await connected();
  await play(pc, 10, (n) => ({ audio: n * 50, video: n * 25 }));
  assert.deepEqual(health, []);
  assert.equal(asked(socket, "stall"), 0);
  link.stop();
});

test("a frozen picture asks the phone to start the call again, and says when it is back", async () => {
  const { pc, socket, health, link } = await connected();
  await play(pc, 2, (n) => ({ audio: n * 50, video: n * 25 }));
  await play(pc, STALL_MS / CHECK_MS, (n) => ({ audio: 200 + n * 50, video: 50 }));
  assert.deepEqual(health, ["reconnecting"]);
  assert.equal(asked(socket, "stall"), 1);

  socket.receive({ type: "offer", description: { type: "offer" }, fresh: true });
  await settle();
  const again = FakePc.last;
  assert.notEqual(again, pc);
  assert.equal(pc.closed, true);
  again.ontrack?.({ streams: [fakeStream(["audio", "video"])] });
  again.connect();
  await play(again, 2, (n) => ({ audio: n * 50, video: n * 25 }));
  assert.deepEqual(health, ["reconnecting", "back"]);
  assert.equal(asked(socket, "recovered"), 1);
  link.stop();
});

test("a stall that lasts is asked about again", async () => {
  const { pc, socket, link } = await connected();
  await play(pc, 20, () => ({ audio: 1, video: 1 }));
  assert.ok(asked(socket, "stall") >= 2);
  link.stop();
});

test("a new call the phone makes before the player saw a stall says reconnecting, then back", async () => {
  const { pc, socket, health, link } = await connected();
  await play(pc, 2, (n) => ({ audio: n * 50, video: n * 25 }));
  socket.receive({ type: "offer", description: { type: "offer" }, fresh: true });
  await settle();
  assert.deepEqual(health, ["reconnecting"]);
  FakePc.last.connect();
  assert.deepEqual(health, ["reconnecting", "back"]);
  link.stop();
});

test("a renegotiation (the camera switched on or off) keeps the connection", async () => {
  const { pc, socket, link } = await connected();
  socket.receive({ type: "offer", description: { type: "offer" } });
  await settle();
  assert.equal(FakePc.last, pc);
  link.stop();
});

test("a phone that drops out and comes back says reconnecting, then back", async () => {
  const { socket, health, link } = await connected();
  socket.receive({ type: "peer", state: "left" });
  assert.deepEqual(health, ["reconnecting"]);
  socket.receive({ type: "peer", state: "joined" });
  socket.receive({ type: "offer", description: { type: "offer" }, fresh: true });
  await settle();
  FakePc.last.connect();
  assert.deepEqual(health, ["reconnecting", "back"]);
  link.stop();
});

test("the player's dropped socket is opened again, without releasing the phone; a refusal is final", async () => {
  const { socket, link } = await connected();
  socket.closed = true;
  socket.onclose?.({ code: 1006 });
  assert.deepEqual(timers.pending.map((t) => t.ms), [1000]);
  await timers.run();
  const second = FakeSocket.last;
  assert.notEqual(second, socket);
  assert.doesNotMatch(second.url, /release/);
  link.recordingState("on");
  assert.deepEqual(second.sent.at(-1), { type: "record-state", state: "on" });
  second.closed = true;
  second.onclose?.({ code: CLOSE_NO_ROOM });
  assert.deepEqual(timers.pending, []);
  link.stop();
});

test("stop() ends the watching", async () => {
  const { link } = await connected();
  link.stop();
  await settle();
  assert.deepEqual(timers.pending, []);
});

test("a player the server has replaced stops watching its call and says nothing more", async () => {
  const { pc, socket, link } = await connected();
  socket.closed = true;
  socket.onclose?.({ code: 4409 });
  const sent = socket.sent.length;
  await play(pc, 10, () => ({ audio: 1, video: 1 }));
  assert.equal(pc.closed, true);
  assert.equal(socket.sent.length, sent);
  assert.deepEqual(timers.pending, []);
  link.stop();
});
