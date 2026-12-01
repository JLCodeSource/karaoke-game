import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { installPage, manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";

const ids = ["tv-root", "tv-frame", "tv-idle", "tv-who", "tv-song", "tv-score-box", "tv-score-label", "tv-score", "tv-upnext", "tv-more", "tv-remote-link", "tv-problem", "tv-start-box", "tv-start"];
const page = installPage(ids, { "tv-frame": "iframe", "tv-upnext": "ol", "tv-start": "button" });
for (const id of ["tv-frame", "tv-score-box", "tv-start-box", "tv-problem", "tv-more"]) page.el(id).hidden = true;
const timers = manualTimers();

const turns = (...list: [string, string, string[], string?][]) => ({ version: 1, turns: list.map(([entry_id, status, singers, artist]) => ({ entry_id, song_id: `s-${entry_id}`, title: `Song ${entry_id}`, artist: artist ?? null, singers, status })) });
let queue = turns(["a", "singing", ["Ann", "Bob"], "Nobody"], ["b", "waiting", []], ["c", "waiting", ["Cat"]]);
const requests: string[] = [];
setGlobal(
  "fetch",
  fetchStub((url, init) => {
    requests.push(`${init?.method ?? "GET"} ${url}`);
    if (url === "/api/v1/queue") return reply(queue);
    if (url === "/api/v1/queue/next") return reply({ turn: null });
    if (url.endsWith("/api/v1/phone/rooms")) return reply({ join_url: "http://192.168.1.20:8080/phone.html#room=r&token=t" });
    return reply({}, { status: 404 });
  }),
);
class FakeSource {
  static last: FakeSource;
  listeners: Record<string, () => void> = {};
  constructor() {
    FakeSource.last = this;
  }
  addEventListener(name: string, fn: () => void): void {
    this.listeners[name] = fn;
  }
  close(): void {}
}
setGlobal("EventSource", FakeSource);
const windowHandlers: Record<string, ((event: unknown) => void)[]> = {};
setGlobal("window", { addEventListener: (type: string, fn: (event: unknown) => void) => void (windowHandlers[type] ??= []).push(fn) });
setGlobal("location", { search: "?fakemic=1&debug=pitch&results=2", origin: "http://localhost:8080" });
setGlobal("navigator", {}); // no autoplay policy: the browser may refuse sound until someone presses something

await import("../js/tv-page.js");
await settle();
const frame = page.el("tv-frame");
const say = (data: unknown, origin = "http://localhost:8080") => windowHandlers["message"]?.forEach((fn) => fn({ data, origin }));
const player = (type: string, score: number) => ({ source: "karaoke-player", type, score });

test("the page declares every element the script uses", () => {
  const html = readFileSync(new URL("../tv.html", import.meta.url), "utf8");
  for (const id of ids) assert.match(html, new RegExp(`id="${id}"`), id);
});

test("the queue is on screen: who sings, the song, and what is up next", () => {
  assert.equal(page.el("tv-who").textContent, "Ann & Bob");
  assert.equal(page.el("tv-song").textContent, "Song a - Nobody");
  assert.deepEqual(page.el("tv-upnext").children.map((li) => li.textContent), ["Anyone - Song b", "Cat - Song c"]);
  assert.equal(page.el("tv-more").hidden, true);
  assert.equal(page.el("tv-idle").hidden, true);
});

test("a phone is told where to find the remote", () => {
  assert.equal(page.el("tv-remote-link").textContent, "http://192.168.1.20:8080/remote.html");
});

test("the browser may refuse sound, so one press starts the night, full screen, and then the song plays", async () => {
  assert.equal(page.el("tv-start-box").hidden, false);
  assert.equal(frame.src, "", "nothing plays before the press");
  await page.el("tv-start").fire("click");
  assert.equal(page.el("tv-start-box").hidden, true);
  assert.equal(page.el("tv-root").fullscreenRequests, 1);
  assert.equal(frame.src, "player.html?id=s-a&singer=Ann+%26+Bob&queue=1&debug=pitch&tv=1&fakemic=1");
  assert.equal(frame.hidden, false);
});

test("the player's live score is shown big, then the final score, then the TV moves on after the results", async () => {
  say(player("score", 61));
  assert.equal(page.el("tv-score").textContent, "61");
  assert.equal(page.el("tv-score-label").textContent, "Score");
  assert.equal(page.el("tv-score-box").hidden, false);
  say(player("ended", 74));
  assert.equal(page.el("tv-score").textContent, "74");
  assert.equal(page.el("tv-score-label").textContent, "Final score");
  assert.equal(timers.pending[0]?.ms, 2000, "?results=2 sets the pause");
  assert.ok(!requests.includes("POST /api/v1/queue/next"));
  await timers.run();
  assert.ok(requests.includes("POST /api/v1/queue/next"));
});

test("messages from other pages, or about other things, are ignored", () => {
  say(player("score", 99), "http://evil.test");
  say({ hello: 1 });
  assert.equal(page.el("tv-score").textContent, "74");
});

test("a change in the queue (a phone's skip) puts the next turn on at once", async () => {
  queue = turns(["b", "singing", []], ["c", "waiting", ["Cat"]]);
  FakeSource.last.listeners["queue"]?.();
  await settle();
  assert.equal(page.el("tv-who").textContent, "Anyone");
  assert.match(frame.src, /^player\.html\?id=s-b&queue=1/);
  assert.equal(page.el("tv-score-box").hidden, true, "the new turn starts without a score");
  assert.deepEqual(page.el("tv-upnext").children.map((li) => li.textContent), ["Cat - Song c"]);
});

test("an empty queue shows the idle screen with the way to add songs", async () => {
  queue = turns();
  FakeSource.last.listeners["queue"]?.();
  await settle();
  assert.equal(page.el("tv-idle").hidden, false);
  assert.equal(frame.hidden, true);
  assert.equal(page.el("tv-who").textContent, "");
  assert.equal(page.el("tv-upnext").children.length, 0);
});

test("trouble with the queue is shown", async () => {
  queue = null as unknown as typeof queue;
  setGlobal("fetch", fetchStub(() => reply({}, { status: 503 })));
  FakeSource.last.listeners["queue"]?.();
  await settle();
  assert.equal(page.el("tv-problem").hidden, false);
  assert.match(page.el("tv-problem").textContent, /catalog database/);
});
