// The party screen between turns: the hand-over names the next singer, waits for their phone and then starts the song.
import { usePlayer } from "../js/party-player.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { FakeMediaStream, FakeSocket, fakeImpls, fakeStream, phoneJoins } from "./fake-rtc.ts";
import { installTvPage } from "./tv-page-fake.ts";

const page = installTvPage();
const started: string[] = [];
usePlayer({ start: async (search) => void started.push(search), stop: async () => {} });
const timers = manualTimers();

const turn = (entry_id: string, singer: string) => ({ version: 1, turns: [{ entry_id, song_id: `s-${entry_id}`, title: `Song ${entry_id}`, artist: "The Placeholders", singers: [singer], status: "singing", has_account: false }] });
let queue = turn("a", "Ann");
setGlobal(
  "fetch",
  fetchStub((url) => {
    if (url === "/api/v1/queue") return reply(queue);
    if (url.endsWith("/api/v1/phone/remote")) return reply({ url: "http://192.0.2.20:8080/remote.html", https: false, qr_svg: '<svg viewBox="0 0 33 33"></svg>' });
    if (url.endsWith("/api/v1/phone/rooms")) return reply({ room: "r1", player_token: "pk", join_url: "https://x/phone.html#room=r1&token=ph", qr_svg: "<svg/>" });
    return reply({}, { status: 404 });
  }),
);
let events: (event: { data: string }) => void = () => {};
setGlobal("EventSource", class {
  private readonly url: string;
  constructor(url: string) {
    this.url = url;
  }
  addEventListener(_name: string, fn: (event: { data: string }) => void): void {
    if (!this.url.endsWith("/tv/events")) events = fn;
  }
  close(): void {}
});
setGlobal("WebSocket", fakeImpls.WebSocketImpl);
setGlobal("RTCPeerConnection", fakeImpls.RTCPeerConnectionImpl);
setGlobal("MediaStream", FakeMediaStream);
const windowHandlers: Record<string, ((event: unknown) => void)[]> = {};
const tvWindow: Record<string, unknown> = { addEventListener: (type: string, fn: (event: unknown) => void) => void (windowHandlers[type] ??= []).push(fn) };
setGlobal("window", tvWindow);
setGlobal("location", { search: "", origin: "http://tv.test" });
setGlobal("navigator", {}); // the browser may refuse sound until someone presses something
await import("../js/tv-page.js");
await settle();

const el = (id: string) => page.el(id);
/** A key or a press anywhere on the TV, as the window hears it. */
const fromWindow = (type: string, fields: object): void => windowHandlers[type]?.forEach((fn) => fn({ target: el("tv-root"), preventDefault() {}, ...fields }));
const seconds = async (n: number): Promise<void> => {
  for (let i = 0; i < n; i++) await timers.run();
  await settle();
};
const next = async (entry: string, singer: string): Promise<void> => {
  queue = turn(entry, singer);
  events({ data: "1" });
  await settle();
};

test("before the night's first song the hand-over names the singer, with the remote's code to scan", () => {
  assert.equal(el("tv-handover").hidden, false);
  assert.equal(el("tv-handover-who").textContent, "Ann");
  assert.equal(el("tv-handover-title").textContent, "Song a");
  assert.equal(el("tv-handover-artist").textContent, "The Placeholders");
  assert.equal(el("tv-handover-mic-text").textContent, "Ann, tap Start microphone on your phone");
  assert.equal(el("tv-handover-dot").hidden, true);
  assert.equal(el("tv-handover-qr").children[0]?.tagName, "svg");
  assert.equal(el("tv-handover-count").textContent, "Starting in 10");
  assert.equal(el("tv-stage").hidden, true);
  assert.equal(el("tv-idle").hidden, true);
  assert.equal(el("tv-start-box").hidden, false);
  assert.deepEqual(started, []);
});

test("pressing Start counts from the top, and at zero the song starts with a note about the microphone", async () => {
  await seconds(4);
  await el("tv-start").fire("click");
  assert.equal(el("tv-start-box").hidden, true);
  assert.equal(el("tv-handover-count").textContent, "Starting in 10");
  await seconds(10);
  assert.equal(el("tv-handover").hidden, true);
  assert.equal(el("tv-handover-qr").children.length, 0);
  assert.deepEqual(started, ["?id=s-a&singer=Ann&queue=1&tv=1"]);
  assert.equal(el("tv-stage").hidden, false);
  assert.equal(el("tv-no-mic").hidden, false);
  assert.match(el("tv-no-mic").textContent, /No microphone yet: tap Start microphone on your phone/);
});

test("once the singer's phone connects the note goes, and their next hand-over is ready and short", async () => {
  const keeper = tvWindow["karaokeTvPhoneRoom"] as { link(request: object): Promise<unknown> };
  await keeper.link({ onStream() {}, onState() {} });
  await settle();
  const ann = { id: "a", name: "Ann", account: false, mic: true, video: false };
  const joining = phoneJoins(FakeSocket.last, ann);
  await timers.run(); // the fake clock: it waits on a timer
  const pc = await joining;
  pc.ontrack?.({ streams: [fakeStream(["audio"])] });
  pc.connect();
  await settle();
  assert.equal(el("tv-no-mic").hidden, true);
  await next("b", "Ann");
  assert.equal(el("tv-handover-mic-text").textContent, "Microphone ready");
  assert.equal(el("tv-handover-dot").hidden, false);
  assert.equal(el("tv-handover-qr").children.length, 0);
  assert.equal(el("tv-handover-count").textContent, "Starting in 3");
});

test("another singer's hand-over frees the room of the last phone, and Enter starts their song at once", async () => {
  await next("c", "Cat");
  assert.match(FakeSocket.last.url, /release=1$/);
  assert.equal(el("tv-handover-mic-text").textContent, "Cat, tap Start microphone on your phone");
  fromWindow("keydown", { key: "Enter" });
  await settle();
  assert.equal(el("tv-handover").hidden, true);
  assert.equal(started.at(-1), "?id=s-c&singer=Cat&queue=1&tv=1");
  assert.equal(el("tv-host-panel").hidden, true);
});

test("during a hand-over the header does not yet say the singer is singing", async () => {
  await next("d", "Dee");
  assert.equal(el("tv-handover").hidden, false);
  assert.equal(el("tv-now-tag").hidden, true);
  await seconds(10);
  assert.equal(el("tv-now-tag").hidden, false);
});

test("the press that starts the night does not leave the host panel over the hand-over", async () => {
  fromWindow("pointerdown", { target: el("tv-start") });
  await el("tv-start").fire("click");
  assert.equal(el("tv-host-panel").hidden, true);
});
