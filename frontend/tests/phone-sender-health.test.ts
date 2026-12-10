// The phone's end of a call whose media has stopped: it starts the call again when the TV asks or when its own counters
// stand still, then joins the room again, with its seat; and it takes a fresh microphone for one the browser ended.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fakeImpls, FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { memoryStorage } from "./helpers.ts";
import { joinAsPhone, type PhoneState } from "../js/phone.js";
import { CHECK_MS, STALL_MS } from "../js/stall.js";

const timers = manualTimers();
// the phone's watch repeats: each round is a timer of its own here, run by hand like the others
setGlobal("setInterval", (fn: () => void, ms: number) => {
  const handle = { id: 0 as unknown as ReturnType<typeof setTimeout> };
  const round = (): void => {
    fn();
    handle.id = setTimeout(round, ms);
  };
  handle.id = setTimeout(round, ms);
  return handle;
});
setGlobal("clearInterval", (handle: { id: ReturnType<typeof setTimeout> }) => clearTimeout(handle.id));
const listeners: (() => void)[] = [];
const page = { visibilityState: "visible", addEventListener: (_: string, fn: () => void) => void listeners.push(fn), removeEventListener: (_: string, fn: () => void) => void listeners.splice(listeners.indexOf(fn), 1) };
setGlobal("document", page);
let now = 0;
let microphones = 0;
const mediaDevices = { getUserMedia: async () => (microphones++, fakeStream(["audio"])) } as unknown as MediaDevices;

async function connected() {
  await timers.run();
  now = 0;
  microphones = 0;
  page.visibilityState = "visible";
  const states: PhoneState[] = [];
  const session = await joinAsPhone({ ...fakeImpls, room: "r", token: "t", origin: "https://192.0.2.10", onState: (s) => states.push(s), mediaDevices, storage: memoryStorage(), now: () => now });
  const socket = FakeSocket.last;
  socket.receive({ type: "resume", secret: "s3cret" });
  socket.receive({ type: "peer", state: "joined" });
  await settle();
  FakePc.last.connect();
  return { session, socket, states };
}

/** `seconds` ticks of the phone's watch, its sender's packets at `at(tick)`. */
async function play(seconds: number, at: (tick: number) => number): Promise<void> {
  for (let tick = 1; tick <= seconds; tick++) {
    FakePc.last.stats = [{ type: "outbound-rtp", kind: "audio", packetsSent: at(tick) }];
    now += CHECK_MS;
    await timers.run();
    await settle();
  }
}

const offers = (socket: FakeSocket) => socket.sent.filter((m) => (m as { type: string }).type === "offer") as { fresh?: boolean }[];

test("every new call says it is new", async () => {
  const { socket, session } = await connected();
  assert.deepEqual(offers(socket).map((o) => o.fresh), [true]);
  session.stop();
});

test("the TV says the media stopped: the phone says reconnecting and starts the call again, once; then back", async () => {
  const { socket, states, session } = await connected();
  const pc = FakePc.last;
  now = STALL_MS;
  socket.receive({ type: "stall" });
  await settle();
  assert.equal(states.at(-1), "reconnecting");
  assert.notEqual(FakePc.last, pc);
  assert.equal(pc.closed, true);
  const again = FakePc.last;
  socket.receive({ type: "stall" }); // the TV asks twice before the new call is up
  await settle();
  assert.equal(FakePc.last, again);
  socket.receive({ type: "recovered" });
  assert.equal(states.at(-1), "connected");
  session.stop();
});

test("the phone's own packets stop: it starts the call again, and when that does not help joins the room again", async () => {
  const { socket, states, session } = await connected();
  const pc = FakePc.last;
  await play(1 + STALL_MS / CHECK_MS, () => 7);
  assert.equal(states.at(-1), "reconnecting");
  assert.notEqual(FakePc.last, pc);
  await play((2 * STALL_MS) / CHECK_MS, () => 0);
  assert.equal(socket.closed, true);
  await timers.run();
  assert.match(FakeSocket.last.url, /resume=s3cret$/);
  session.stop();
});

test("a call that has failed counts as stopped, whatever its counters say", async () => {
  const { states, session } = await connected();
  FakePc.last.connectionState = "failed";
  await play(1 + STALL_MS / CHECK_MS, (n) => n * 10);
  assert.equal(states.at(-1), "reconnecting");
  session.stop();
});

test("a page in the background is not judged by its throttled timers", async () => {
  const { states, session } = await connected();
  page.visibilityState = "hidden";
  await play(20, () => 7);
  assert.equal(states.includes("reconnecting"), false);
  session.stop();
});

test("back in front with a microphone the browser ended, the phone takes a new one and calls again", async () => {
  const { socket, session } = await connected();
  const [track] = session.stream.getAudioTracks();
  track!.stop(); // as a phone does to a backgrounded page
  listeners.forEach((fn) => fn());
  await settle();
  assert.equal(microphones, 2);
  assert.equal(session.stream.getAudioTracks().length, 1);
  assert.notEqual(session.stream.getAudioTracks()[0], track);
  assert.equal(offers(socket).length, 2);
  session.stop();
  assert.equal(listeners.length, 0);
});

test("a phone the server has let go ends its call and watches nothing", async () => {
  const { socket, states, session } = await connected();
  const pc = FakePc.last;
  socket.closed = true;
  socket.onclose?.({ code: 4410 });
  await play(10, () => 7);
  assert.equal(pc.closed, true);
  assert.equal(states.at(-1), "released");
  assert.deepEqual(timers.pending, []);
  session.stop();
});
