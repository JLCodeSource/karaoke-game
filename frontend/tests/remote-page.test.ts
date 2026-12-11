import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { FakeElement, installPage, manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, missingIds, reply, readCss } from "./helpers.ts";

const ids = ["remote-who", "remote-song", "remote-next", "remote-queue", "remote-queue-empty", "remote-form", "remote-search", "remote-singers", "remote-fair", "remote-results", "remote-results-empty", "remote-notice", "remote-problem", "remote-add-mic", "remote-disconnect", "remote-duet", "remote-takeover", "remote-asking", "remote-asking-text", "remote-allow", "remote-refuse"];
const page = installPage(ids, { "remote-next": "button", "remote-add-mic": "button", "remote-disconnect": "button", "remote-queue": "ol", "remote-results": "ul", "remote-search": "input", "remote-singers": "input", "remote-fair": "input" });
for (const id of ["remote-notice", "remote-problem", "remote-results-empty"]) page.el(id).hidden = true;
const timers = manualTimers();

type QueueTurn = { entry_id: string; song_id: string; title: string; artist: null; singers: string[]; status: string; mine?: boolean };
let queue: { version: number; turns: QueueTurn[]; host?: boolean } = {
  version: 1,
  turns: [
    { entry_id: "a", song_id: "s-a", title: "Song a", artist: null, singers: ["Ann"], status: "singing" },
    // this phone queued both waiting turns: the server marks them mine, so their buttons show
    { entry_id: "b", song_id: "s-b", title: "Song b", artist: null, singers: [], status: "waiting", mine: true },
    { entry_id: "c", song_id: "s-c", title: "Song c", artist: null, singers: ["Cat"], status: "waiting", mine: true },
  ],
};
const songs = [
  { song_id: "s1", title: "Tune one", artist: "Nobody", status: "completed", has_lyrics: true },
  { song_id: "s2", title: "Tune two", artist: null, status: "processing", has_lyrics: null },
];
const requests: { method: string; url: string; body: unknown }[] = [];
let queueStatus = 200;
setGlobal(
  "fetch",
  fetchStub((url, init) => {
    requests.push({ method: init?.method ?? "GET", url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (url === "/api/v1/queue" && (init?.method ?? "GET") === "GET") return queueStatus === 200 ? reply(queue) : reply({}, { status: queueStatus });
    if (url === "/api/v1/queue") return reply({ entry_id: "new" }, { status: 201 });
    if (url === "/api/v1/queue/next") return reply({ turn: queue.turns[1] });
    if (url.startsWith("/api/v1/queue/")) return reply(null, { status: 204 });
    if (url.startsWith("/api/v1/songs")) return reply(songs);
    return reply({}, { status: 404 });
  }),
);
const navigated: string[] = [];
setGlobal("location", { assign: (url: string) => void navigated.push(url) });
class FakeSource {
  static last: FakeSource;
  closed = false;
  listeners: Record<string, () => void> = {};
  constructor() {
    FakeSource.last = this;
  }
  addEventListener(name: string, fn: () => void): void {
    this.listeners[name] = fn;
  }
  close(): void {
    this.closed = true;
  }
}
setGlobal("EventSource", FakeSource);
await import("../js/remote-page.js");
await settle();
const writes = () => requests.filter((r) => r.method !== "GET" && !r.url.startsWith("/api/v1/tv/"));
const deskCalls = () => requests.filter((r) => r.url.startsWith("/api/v1/tv/")).map((r) => `${r.method} ${r.url.replace(/remotes\/.*/, "remotes/ID")}`);
const buttonsOf = (li: FakeElement) => li.querySelectorAll("button");
/** The server says the queue changed: the page asks for it again and redraws. */
const queueChanged = async () => {
  FakeSource.last.listeners["queue"]?.();
  await settle();
};

test("the page declares every element the script uses", () => {
  const html = readFileSync(new URL("../remote.html", import.meta.url), "utf8");
  assert.deepEqual(missingIds(html, ids), []);
  assert.match(html, /name="viewport"/, "it is made for a phone");
});

test("the queue: who sings now, and each waiting turn with earlier, later and remove buttons", () => {
  assert.equal(page.el("remote-who").textContent, "Ann");
  assert.equal(page.el("remote-song").textContent, "Song a");
  const rows = page.el("remote-queue").children;
  assert.deepEqual(rows.map((li) => li.querySelector(".turn")?.textContent), ["Anyone - Song b", "Cat - Song c"]);
  assert.deepEqual(buttonsOf(rows[0] as FakeElement).map((b) => [b.textContent, b.disabled]), [["↑", true], ["↓", false], ["✕", false]]);
  assert.deepEqual(buttonsOf(rows[1] as FakeElement).map((b) => [b.textContent, b.disabled]), [["↑", false], ["↓", true], ["✕", false]]);
  assert.equal(buttonsOf(rows[0] as FakeElement)[1]?.attributes["aria-label"], "Later: Anyone - Song b");
  assert.equal(page.el("remote-queue-empty").hidden, true);
});

test("the library is listed, and only a song that is ready has an Add button", () => {
  const rows = page.el("remote-results").children;
  assert.deepEqual(rows.map((li) => li.querySelector(".song")?.textContent), ["Tune one - Nobody", "Tune two"]);
  assert.equal(buttonsOf(rows[0] as FakeElement).length, 1);
  assert.equal(buttonsOf(rows[0] as FakeElement)[0]?.textContent, "Add");
  assert.equal(buttonsOf(rows[1] as FakeElement).length, 0);
  assert.equal(rows[1]?.className, "unplayable");
});

test("typing in the search waits for a pause, then asks for those songs", async () => {
  page.el("remote-search").value = "tune";
  await page.el("remote-search").fire("input");
  assert.ok(!requests.some((r) => r.url.includes("q=tune")), "not yet: the person is still typing");
  await timers.run();
  assert.ok(requests.some((r) => r.url === "/api/v1/songs?q=tune&sort=title"));
});

test("Add queues the song for the names typed, with fair rotation as ticked, and says so", async () => {
  page.el("remote-singers").value = "Ann, Bob";
  page.el("remote-fair").checked = true;
  await buttonsOf(page.el("remote-results").children[0] as FakeElement)[0]?.fire("click");
  await settle();
  assert.deepEqual(writes().at(-1), { method: "POST", url: "/api/v1/queue", body: { song_id: "s1", singers: ["Ann", "Bob"], fair: true } });
  assert.equal(page.el("remote-notice").hidden, false);
  assert.equal(page.el("remote-notice").textContent, "Added Tune one - Nobody for Ann & Bob");
});

test("earlier, later and remove act on that turn", async () => {
  const row = page.el("remote-queue").children[1] as FakeElement;
  const [up, down, remove] = buttonsOf(row);
  await up?.fire("click");
  assert.deepEqual(writes().at(-1), { method: "POST", url: "/api/v1/queue/c/move", body: { by: -1 } });
  await down?.fire("click"); // the last turn has no later place: the button is disabled, and a press is still harmless
  await remove?.fire("click");
  assert.deepEqual(writes().at(-1), { method: "DELETE", url: "/api/v1/queue/c", body: undefined });
});

test("Skip asks for a second tap while someone sings, then moves on", async () => {
  const next = page.el("remote-next");
  assert.equal(next.textContent, "Skip to the next turn");
  const before = writes().length;
  await next.fire("click");
  assert.equal(next.textContent, "Tap again to skip");
  assert.equal(writes().length, before);
  await next.fire("click");
  assert.deepEqual(writes().at(-1), { method: "POST", url: "/api/v1/queue/next", body: undefined });
  assert.equal(next.textContent, "Skip to the next turn");
});

test("asking for the second tap marks the big button, and keeps it the page's primary button", async () => {
  const next = page.el("remote-next");
  next.className = "btn btn-primary"; // as remote.html declares it
  await next.fire("click");
  const asking = next.className;
  await next.fire("click"); // both taps before any assert, so the queue moves on as the next tests expect
  assert.deepEqual(asking.split(" ").sort(), ["btn", "btn-primary", "confirming"], "the confirm step keeps the button's own look");
  assert.equal(next.className, "btn btn-primary");
});

test("a guest's phone has no buttons on a turn someone else queued; a host's phone has them on every turn", async () => {
  const theirs = { entry_id: "d", song_id: "s-d", title: "Song d", artist: null, singers: ["Dan"], status: "waiting", mine: false };
  const redraw = async (next: typeof queue) => {
    queue = next;
    await queueChanged();
    return page.el("remote-queue").children[0] as FakeElement;
  };
  assert.equal(buttonsOf(await redraw({ version: 3, turns: [theirs] })).length, 0);
  assert.deepEqual(buttonsOf(await redraw({ version: 4, turns: [theirs], host: true })).map((b) => b.textContent), ["↑", "↓", "✕"]);
});

test("a change anywhere redraws the queue; an empty queue says so and disables the big button", async () => {
  queue = { version: 2, turns: [] };
  await queueChanged();
  assert.equal(page.el("remote-queue").children.length, 0);
  assert.equal(page.el("remote-queue-empty").hidden, false);
  assert.equal(page.el("remote-who").textContent, "");
  assert.equal(page.el("remote-next").disabled, true);
  assert.equal(page.el("remote-next").textContent, "Nobody is waiting");
});

test("with no songs at all, the search says none are added yet rather than that none match", async () => {
  const library = songs.splice(0);
  page.el("remote-search").value = "";
  await page.el("remote-search").fire("input");
  await timers.run();
  await settle();
  assert.equal(page.el("remote-results-empty").hidden, false);
  assert.match(page.el("remote-results-empty").textContent, /^No songs yet\. Add songs on the computer/);
  songs.push(...library);
});

// design audit R1: with nobody waiting, the big button is a dead button that still looks pressable
test("with nobody waiting, the big button reads as a line of text, not a button", () => {
  const css = readCss("remote");
  const rule = css.slice(css.indexOf("#remote-next:disabled {"), css.indexOf("}", css.indexOf("#remote-next:disabled {")));
  // the page's own background, not none: the line stays fixed over the lists as they scroll under it
  for (const plain of ["background: var(--bg)", "border-color: transparent", "box-shadow: none"]) assert.ok(rule.includes(plain), `the idle button keeps its ${plain.split(":")[0]}`);
});

test("trouble is shown on the page", async () => {
  queueStatus = 503;
  await queueChanged();
  assert.equal(page.el("remote-problem").hidden, false);
  assert.match(page.el("remote-problem").textContent, /catalog database/);
});

test("the remote says it is connected as soon as it opens, so the TV can drop its connect-a-remote code", () => {
  assert.equal(deskCalls()[0], "PUT /api/v1/tv/remotes/ID"); // (and again every few seconds: other tests move the clock)
});

test("'Add a mic' asks the TV for a code, and the notice says where to look", async () => {
  const html = readFileSync(new URL("../remote.html", import.meta.url), "utf8");
  assert.match(html, /<button id="remote-add-mic"[^>]*>Add a mic<\/button>/);
  assert.match(html, /<button id="remote-disconnect"[^>]*>Disconnect<\/button>/);
  await page.el("remote-add-mic").fire("click");
  await settle();
  assert.ok(deskCalls().includes("POST /api/v1/tv/mic"));
  assert.match(page.el("remote-notice").textContent, /code is on the TV/);
  assert.equal(page.el("remote-notice").hidden, false);
});

test("'Disconnect' leaves the TV and goes back to the app, home page first", async () => {
  await page.el("remote-disconnect").fire("click");
  await settle();
  assert.ok(deskCalls().includes("DELETE /api/v1/tv/remotes/ID"));
  assert.equal(FakeSource.last.closed, true, "no longer following the queue");
  assert.deepEqual(navigated, ["/"]);
});
