import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, settle } from "./fake-dom.ts";
import { fakeImpls, FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { joinAsPhone, type PhoneState } from "../js/phone.js";

// A phone whose connection to the server drops (a Wi-Fi blip, a network change) joins again by itself, showing the
// resume secret it was given, so the singer need not reload the page.

const timers = manualTimers();
const mediaDevices = { getUserMedia: async () => fakeStream(["audio"]) } as unknown as MediaDevices;

function memoryStorage() {
  const items = new Map<string, string>();
  return { items, getItem: (key: string) => items.get(key) ?? null, setItem: (key: string, value: string) => void items.set(key, value) };
}

async function join() {
  await timers.run(); // nothing left over from an earlier test
  const states: PhoneState[] = [];
  const session = await joinAsPhone({ ...fakeImpls, room: "r", token: "t", origin: "https://192.0.2.10", onState: (s) => states.push(s), mediaDevices, storage: memoryStorage() });
  const first = FakeSocket.last;
  first.receive({ type: "resume", secret: "s3cret" });
  first.receive({ type: "peer", state: "joined" });
  await settle();
  FakePc.last.connect();
  return { states, session, first };
}

/** The network drops the socket: the browser reports an abnormal close (1006). */
function drop(socket: FakeSocket): void {
  socket.closed = true;
  socket.onclose?.({ code: 1006 });
}

test("a dropped socket says it is reconnecting, then joins again with its resume secret and offers anew", async () => {
  const { states, first } = await join();
  const pc = FakePc.last;
  drop(first);
  assert.equal(states.at(-1), "reconnecting");
  assert.deepEqual(timers.pending.map((t) => t.ms), [1000], "it waits a moment before trying again");
  await timers.run();
  const second = FakeSocket.last;
  assert.notEqual(second, first);
  assert.match(second.url, /role=phone&token=t&resume=s3cret$/);
  second.receive({ type: "resume", secret: "s3cret" });
  second.receive({ type: "peer", state: "joined" });
  await settle();
  assert.equal(pc.closed, true, "the old call is replaced");
  assert.notEqual(FakePc.last, pc);
  assert.equal((second.sent[0] as { type: string }).type, "offer");
  FakePc.last.connect();
  assert.equal(states.at(-1), "connected");
});

test("attempts that fail wait longer each time, up to a limit, and a join that works starts the wait over", async () => {
  const { first } = await join();
  drop(first);
  const waits: number[] = [];
  for (let i = 0; i < 6; i++) {
    waits.push(...timers.pending.map((t) => t.ms));
    await timers.run();
    drop(FakeSocket.last);
  }
  assert.deepEqual(waits, [1000, 2000, 4000, 8000, 15000, 15000]);
  await timers.run();
  FakeSocket.last.receive({ type: "resume", secret: "s3cret" });
  drop(FakeSocket.last);
  assert.deepEqual(timers.pending.map((t) => t.ms), [1000]);
});

test("a close the server explains is final: the phone does not try again", async () => {
  const final: Record<number, PhoneState> = { 4401: "refused", 4404: "refused", 4410: "released", 4423: "taken", 4409: "closed", 4403: "closed", 4400: "closed", 1009: "closed" };
  for (const [code, state] of Object.entries(final)) {
    const { states, first } = await join();
    const sockets = FakeSocket.all.length;
    first.closed = true;
    first.onclose?.({ code: Number(code) });
    assert.equal(states.at(-1), state, `close ${code}`);
    assert.deepEqual(timers.pending, [], `close ${code} is not retried`);
    await timers.run();
    assert.equal(FakeSocket.all.length, sockets);
  }
});

test("Stop while it waits to reconnect cancels the attempt; Stop after it closes the new socket", async () => {
  const waiting = await join();
  drop(waiting.first);
  const sockets = FakeSocket.all.length;
  waiting.session.stop();
  assert.deepEqual(timers.pending, []);
  assert.equal(FakeSocket.all.length, sockets);

  const rejoined = await join();
  drop(rejoined.first);
  await timers.run();
  rejoined.session.stop();
  assert.equal(FakeSocket.last.closed, true);
  await settle();
  assert.deepEqual(timers.pending, [], "the close Stop asked for is no drop");
});

test("after reconnecting, the singer's recording request goes out on the new socket", async () => {
  const { session, first } = await join();
  drop(first);
  await timers.run();
  session.setRecording(true);
  assert.deepEqual(FakeSocket.last.sent.at(-1), { type: "record", on: true, overlay: false });
  assert.equal(first.sent.some((m) => (m as { type: string }).type === "record"), false);
});
