// Characterisation: the player opened with no song (?): the song library, the shared queue, and the song-id form.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle, type FakeElement } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer } from "./player-page.ts";

const player = installPlayer("");
const { page } = player;
const timers = manualTimers();

class FakeEventSource {
  static last: FakeEventSource;
  handlers: Record<string, (() => void)[]> = {};
  url: string;
  constructor(url: string) {
    this.url = url;
    FakeEventSource.last = this;
  }
  addEventListener(type: string, fn: () => void): void {
    (this.handlers[type] ??= []).push(fn);
  }
  close(): void {}
  emit(type: string): void {
    this.handlers[type]?.forEach((fn) => fn());
  }
}
setGlobal("EventSource", FakeEventSource);
setGlobal("navigator", {});

const calls: { url: string; method: string; body: string }[] = [];
let queue: { status: number; turns: object[]; host?: boolean } = { status: 200, turns: [] };
let songs: { status: number; list: object[] } = { status: 200, list: [] };
let queueWrite: { status: number } = { status: 200 };
let songWrite = 202; // the answer to a retry or a removal of a song
const statuses: Record<string, object> = {
  s7: { song_id: "s7", status: "failed", stages: { upload: "complete", separation: "error", melody: "pending", lyrics: "none" }, error: "out of GPU memory" },
  s8: { song_id: "s8", status: "processing", stages: { upload: "complete", separation: "processing", melody: "pending", lyrics: "none" }, error: null },
};
setGlobal(
  "fetch",
  fetchStub((url, init) => {
    calls.push({ url, method: init?.method ?? "GET", body: String(init?.body ?? "") });
    if (url === "/api/v1/me") return reply({}, { status: 401 });
    if (url === "/api/v1/queue" && (init?.method ?? "GET") === "GET") return reply({ version: 1, turns: queue.turns, host: queue.host }, { status: queue.status });
    if (url.startsWith("/api/v1/queue")) return reply({ detail: "queue write failed" }, { status: queueWrite.status === 200 ? 204 : queueWrite.status });
    if (url.startsWith("/api/v1/songs?")) return reply(songs.list, { status: songs.status });
    if (url === "/songs/missing") return reply({}, { status: 404 });
    const status = /^\/songs\/(\w+)\/status$/.exec(url);
    if (status) return reply(statuses[status[1] ?? ""] ?? {}, { status: status[1] && statuses[status[1]] ? 200 : 404 });
    if (url.startsWith("/api/v1/songs/")) return songWrite < 300 ? reply(songWrite === 204 ? null : { song_id: "s7" }, { status: songWrite }) : reply({ detail: "Host only" }, { status: songWrite });
    return reply({}, { status: 404 });
  }),
);
queue = { status: 503, turns: [] };
await import("../js/app.js");
await settle();

const singing = { entry_id: "e1", song_id: "s1", title: "Alpha", singers: ["Ann"], status: "singing" };
const waiting = { entry_id: "e2", song_id: "s2", title: "Beta", singers: [], status: "waiting", mine: true }; // queued on this browser
const rows = (id: string) => page.el(id).children;

test("with no song chosen the player shows the library and the queue, not the player", () => {
  assert.equal(page.el("player").hidden, true);
  assert.equal(page.el("song-form").hidden, true, "the song-id box is for debugging");
  assert.equal(page.el("status").textContent, "");
  assert.equal(page.el("account-link").title, "", "nobody is signed in");
  assert.deepEqual(page.el("song-sort").options.map((o) => o.textContent), ["Newest", "Title", "Artist"]);
  assert.equal(FakeEventSource.last.url, "/api/v1/queue/events");
});

test("without the catalog database the queue says so, while the (empty) library is still shown", () => {
  assert.equal(page.el("queue-box").hidden, false);
  assert.equal(page.el("queue-error").textContent, "The shared queue needs the catalog database.");
  assert.equal(page.el("queue-error").hidden, false);
  assert.equal(page.el("queue-start").disabled, true);
  assert.equal(page.el("song-list-box").hidden, false);
  assert.equal(page.el("song-empty").hidden, false);
});

test("another failure of the queue is shown as its own message", async () => {
  queue = { status: 500, turns: [] };
  FakeEventSource.last.emit("queue");
  await settle();
  assert.equal(page.el("queue-error").textContent, "Queue request failed (500)");
});

test("the queue lists turns: the singing one marked, the rest with move and remove buttons", async () => {
  queue = { status: 200, turns: [singing, waiting] };
  FakeEventSource.last.emit("queue");
  await settle();
  assert.equal(page.el("queue-error").hidden, true);
  const [now, next] = rows("queue-list");
  assert.equal(now?.className, "singing");
  assert.equal(now?.textContent, "Now: Ann - Alpha");
  assert.equal(now?.children.length, 0);
  assert.deepEqual(next?.children.map((b) => b.textContent), ["\u2191", "\u2193", "\u2715"]);
  assert.equal(next?.children[2]?.attributes["aria-label"], "Remove: Anyone - Beta");
  assert.equal(page.el("queue-start").textContent, "Next turn");
  assert.equal(page.el("queue-start").disabled, false);
});

test("the buttons move or remove a turn on the server; a refusal is shown", async () => {
  const [, next] = rows("queue-list");
  await next?.children[0]?.fire("click");
  await next?.children[1]?.fire("click");
  await next?.children[2]?.fire("click");
  const writes = calls.filter((c) => c.url.startsWith("/api/v1/queue/e2"));
  assert.deepEqual(writes.map((w) => [w.method, w.url, w.body]), [
    ["POST", "/api/v1/queue/e2/move", '{"by":-1}'],
    ["POST", "/api/v1/queue/e2/move", '{"by":1}'],
    ["DELETE", "/api/v1/queue/e2", ""],
  ]);
  queueWrite = { status: 500 };
  await next?.children[0]?.fire("click");
  await settle();
  assert.equal(page.el("status").textContent, "queue write failed");
  queueWrite = { status: 200 };
});

test("a turn someone else queued has no buttons, unless this browser is a host's", async () => {
  const theirs = { ...waiting, entry_id: "e3", mine: false };
  queue = { status: 200, turns: [theirs] };
  FakeEventSource.last.emit("queue");
  await settle();
  assert.equal(rows("queue-list")[0]?.children.length, 0);
  queue = { status: 200, turns: [theirs], host: true };
  FakeEventSource.last.emit("queue");
  await settle();
  assert.deepEqual(rows("queue-list")[0]?.children.map((b) => b.textContent), ["\u2191", "\u2193", "\u2715"]);
});

test("with nobody singing the button starts the first turn, and is off when nobody waits", async () => {
  queue = { status: 200, turns: [waiting] };
  FakeEventSource.last.emit("queue");
  await settle();
  assert.equal(page.el("queue-start").textContent, "Start the first turn");
  queue = { status: 200, turns: [] };
  FakeEventSource.last.emit("queue");
  await settle();
  assert.equal(page.el("queue-start").disabled, true);
});

test("a burst of queue events is refreshed one after another", async () => {
  queue = { status: 200, turns: [waiting] };
  const before = calls.filter((c) => c.url === "/api/v1/queue" && c.method === "GET").length;
  for (let i = 0; i < 3; i++) FakeEventSource.last.emit("queue");
  await settle();
  assert.equal(calls.filter((c) => c.url === "/api/v1/queue" && c.method === "GET").length, before + 3);
});

test("the library lists the songs: playable ones link and queue, others say why not", async () => {
  songs = {
    status: 200,
    list: [
      { song_id: "a b", title: "Alpha", artist: "Nobody", status: "completed", has_lyrics: true, has_cover: true, created_at: 2, difficulty: { stars: 3, lowest: "C3", highest: "G4", range_semitones: 19 } },
      { song_id: "s3", title: "Gamma", status: "processing", has_lyrics: false, created_at: 1 },
    ],
  };
  page.el("song-sort").value = "title";
  await page.el("song-sort").fire("change");
  assert.ok(calls.some((c) => c.url === "/api/v1/songs?sort=title"));
  assert.equal(page.el("song-list-box").hidden, false);
  assert.equal(page.el("song-count").textContent, "(2)");
  assert.equal(page.el("song-empty").hidden, true);
  const [alpha, gamma] = rows("song-list");
  assert.equal(alpha?.querySelector("a")?.href, "?id=a%20b");
  assert.equal(alpha?.querySelector("a")?.textContent, "Alpha - Nobody");
  assert.equal(alpha?.querySelector(".stars")?.textContent, "\u2605\u2605\u2605\u2606\u2606");
  assert.match(alpha?.querySelector(".stars")?.title ?? "", /^Difficulty 3 of 5: C3 to G4/);
  assert.deepEqual(alpha?.querySelectorAll(".badge").map((b) => b.textContent), ["lyrics"]);
  assert.equal(gamma?.className, "unplayable");
  assert.ok(!gamma?.querySelectorAll("button").some((b) => b.textContent === "Queue"), "a song that is not ready cannot be queued");
  assert.deepEqual(gamma?.querySelectorAll(".badge").map((b) => b.textContent), ["no lyrics", "being prepared"]);
  assert.equal(gamma?.querySelector(".stars"), null);
  assert.equal(alpha?.querySelector("img")?.src, "/api/v1/songs/a%20b/cover");
  assert.equal(alpha?.querySelector("img")?.className, "cover");
  assert.equal(alpha?.querySelector("img")?.alt, "");
  assert.equal(alpha?.querySelector("img")?.loading, "lazy");
  assert.equal(gamma?.querySelector("img"), null);
});

test("Queue adds a turn for the named singers, fair or not; a refusal is shown", async () => {
  page.el("queue-singer").value = "Ann and Bob";
  page.el("queue-fair").checked = false;
  const add = rows("song-list")[0]?.querySelector("button");
  await add?.fire("click");
  const post = calls.findLast((c) => c.url === "/api/v1/queue" && c.method === "POST");
  assert.deepEqual(JSON.parse(post?.body ?? "{}"), { song_id: "a b", singers: ["Ann", "Bob"], fair: false });
  queueWrite = { status: 500 };
  await add?.fire("click");
  await settle();
  assert.equal(page.el("status").textContent, "queue write failed");
  queueWrite = { status: 200 };
});

test("typing in the search box asks again once typing has paused, and an empty answer says so", async () => {
  songs = { status: 200, list: [] };
  const before = calls.filter((c) => c.url.startsWith("/api/v1/songs?")).length;
  page.el("song-search").value = "zz";
  await page.el("song-search").fire("input");
  await page.el("song-search").fire("input");
  assert.equal(calls.filter((c) => c.url.startsWith("/api/v1/songs?")).length, before, "not yet");
  assert.equal(timers.pending.length, 1, "one wait, restarted by each key");
  await timers.run();
  await settle();
  assert.ok(calls.some((c) => c.url === "/api/v1/songs?q=zz&sort=title"));
  assert.equal(page.el("song-empty").hidden, false);
  assert.equal(page.el("song-count").textContent, "");
  assert.equal(rows("song-list").length, 0);
});

test("a library that cannot be listed leaves the page as it was", async () => {
  songs = { status: 500, list: [{ song_id: "x", title: "X" }] };
  page.el("song-empty").hidden = true;
  await page.el("song-sort").fire("change");
  assert.equal(page.el("song-empty").hidden, true);
  assert.equal(page.el("status").textContent, "queue write failed", "no new message");
});

test("the song-id form: nothing typed, or a song that is missing, is explained; the form does not reload the page", async () => {
  const event = await page.el("song-form").fire("submit");
  await settle();
  assert.equal(event.defaultPrevented, true);
  assert.equal(page.el("status").textContent, "Choose a song below, or open with ?mock=1.");
  page.el("song-id").value = " missing ";
  await page.el("song-form").fire("submit");
  await settle();
  assert.equal(page.el("status").textContent, "Song not found.");
  assert.equal(page.el("player").hidden, true, "the player is shown only once a song loads");
});

test("the next-turn button opens the next turn, or says nobody waits", async () => {
  queue = { status: 200, turns: [waiting] };
  FakeEventSource.last.emit("queue");
  await settle();
  await page.el("queue-start").fire("click");
  await settle();
  assert.equal(page.el("status").textContent, "Nobody is waiting in the queue.", "the stub answers 204 for the next turn");
});

test("a song still being prepared keeps its cover in the list", async () => {
  songs = { status: 200, list: [{ song_id: "s9", title: "Delta", status: "processing", has_cover: true, created_at: 1 }] };
  page.el("song-search").value = "";
  await page.el("song-sort").fire("change");
  await settle();
  const [delta] = rows("song-list");
  assert.equal(delta?.className, "unplayable");
  assert.equal(delta?.querySelector("img")?.src, "/api/v1/songs/s9/cover");
  assert.match(delta?.textContent ?? "", /^Delta/);
});

// design audit P2: a failed or unfinished song was a dead end, its tag saying neither why nor what to do
const listOf = async (list: object[]) => {
  songs = { status: 200, list };
  page.el("song-search").value = "";
  await page.el("song-sort").fire("change");
  await settle();
};
const press = async (el: FakeElement | null | undefined) => {
  await el?.fire("click");
  await settle();
};
const buttonIn = (li: ReturnType<typeof rows>[number] | undefined, text: string) => li?.querySelectorAll("button").find((b) => b.textContent === text);

test("a song being prepared: its tag opens what each step is doing, with nothing to press", async () => {
  await listOf([{ song_id: "s8", title: "Epsilon", status: "processing", created_at: 1 }]);
  const [row] = rows("song-list");
  await press(buttonIn(row, "being prepared"));
  assert.ok(calls.some((c) => c.url === "/songs/s8/status"));
  assert.equal(row?.querySelector(".song-why")?.textContent, "Uploaded: done. Separating vocals: working. Finding the notes: waiting. It can be sung once every step is done.");
  assert.equal(buttonIn(row, "Try again"), undefined);
});

test("a failed song: its tag says why, and Try again queues it again", async () => {
  await listOf([{ song_id: "s7", title: "Zeta", status: "failed", created_at: 1 }]);
  const [row] = rows("song-list");
  await press(buttonIn(row, "failed"));
  assert.equal(row?.querySelector(".song-why")?.textContent, "It failed while separating vocals: out of GPU memory.");
  const listed = calls.filter((c) => c.url.startsWith("/api/v1/songs?")).length;
  songWrite = 202;
  await press(buttonIn(row, "Try again"));
  assert.ok(calls.some((c) => c.url === "/api/v1/songs/s7/reprocess" && c.method === "POST"));
  assert.equal(page.el("status").textContent, "Zeta is queued again: it can be sung once it is ready.");
  assert.ok(calls.filter((c) => c.url.startsWith("/api/v1/songs?")).length > listed, "the list is asked for again");
});

test("a failed song can be removed, after a second press to be sure", async () => {
  await listOf([{ song_id: "s7", title: "Zeta", status: "failed", created_at: 1 }]);
  const [row] = rows("song-list");
  await press(buttonIn(row, "failed"));
  await press(buttonIn(row, "Remove"));
  assert.ok(!calls.some((c) => c.method === "DELETE" && c.url === "/api/v1/songs/s7"), "one press removes nothing");
  songWrite = 204;
  await press(buttonIn(row, "Press again to remove"));
  assert.ok(calls.some((c) => c.method === "DELETE" && c.url === "/api/v1/songs/s7"));
  assert.equal(page.el("status").textContent, "Zeta is removed.");
});

test("retrying or removing without a host's sign-in says who can, and where", async () => {
  await listOf([{ song_id: "s7", title: "Zeta", status: "failed", created_at: 1 }]);
  const [row] = rows("song-list");
  await press(buttonIn(row, "failed"));
  songWrite = 403;
  await press(buttonIn(row, "Try again"));
  assert.equal(page.el("status").textContent, "Only a host can retry or remove a song: a host signs in on the account page.");
});
