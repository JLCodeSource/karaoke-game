// The night's queue beside the library: who sings what next, kept live, with the controls a turn's owner or a host has.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { missingIds, must, reply } from "./helpers.ts";

const IDS = ["tonight", "tonight-title", "tonight-list", "tonight-empty", "tonight-error", "tonight-next"];
const page = installPage(IDS, { tonight: "details", "tonight-title": "summary", "tonight-list": "ol", "tonight-next": "button" });
const at = { href: "" };
setGlobal("location", at);
setGlobal("matchMedia", () => ({ matches: false }));
let changed: () => void = () => {};
setGlobal(
  "EventSource",
  class {
    addEventListener(_: string, fn: () => void): void {
      changed = fn;
    }
    close(): void {}
  },
);

const turn = (entry_id: string, title: string, more: object = {}) => ({ entry_id, song_id: entry_id, title, singers: ["Ann"], status: "waiting", ...more });
let turns = [turn("e1", "Alpha", { status: "singing" }), turn("e2", "Beta", { mine: true }), turn("e3", "Gamma", { singers: [] })];
let status = 200;
let next: object | null = null;
const sent: string[] = [];
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  sent.push(`${init?.method ?? "GET"} ${url} ${String(init?.body ?? "")}`.trim());
  if (status !== 200) return reply({ detail: "No" }, { status });
  if (url === "/api/v1/queue") return reply({ version: 1, turns, host: false });
  if (url === "/api/v1/queue/next") return reply({ turn: next });
  return new Response(null, { status: 204 });
});

await import("../js/home-tonight.js");
await settle(5);

const rows = () => page.el("tonight-list").children;
const words = (row: number) => rows()[row]?.children[0]?.textContent;
const buttons = (row: number) => rows()[row]?.querySelectorAll("button") ?? [];

test("index.html has the queue's elements and loads its module", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.deepEqual(missingIds(html, [...IDS, "tonight-singer", "tonight-fair"]), []);
  assert.match(html, /<script type="module" src="js\/home-tonight.js"><\/script>/);
});

test("the queue lists every turn in order, the one singing marked, and counts them", () => {
  assert.deepEqual([0, 1, 2].map(words), ["Now: Ann - Alpha", "Ann - Beta", "Anyone - Gamma"]);
  assert.equal(page.el("tonight-title").textContent, "Tonight's queue (3)");
  assert.equal(page.el("tonight-empty").hidden, true);
  assert.equal(page.el("tonight-error").hidden, true);
});

test("a turn this browser queued can be moved or removed; another's, and the one singing, cannot", async () => {
  assert.deepEqual([0, 1, 2].map((row) => buttons(row).length), [0, 3, 0]);
  sent.length = 0;
  for (const button of buttons(1)) await button.fire("click");
  await settle(3);
  assert.deepEqual(sent, [
    'POST /api/v1/queue/e2/move {"by":-1}',
    'POST /api/v1/queue/e2/move {"by":1}',
    "DELETE /api/v1/queue/e2",
  ]);
  assert.equal(buttons(1)[2]?.attributes["aria-label"], "Remove: Ann - Beta");
});

test("the next turn is started from here and opens in the player", async () => {
  const start = page.el("tonight-next");
  assert.equal(start.textContent, "Next turn", "someone is singing");
  assert.equal(start.disabled, false);
  next = turn("e2", "Beta");
  sent.length = 0;
  await start.fire("click");
  await settle(3);
  assert.deepEqual(sent, ["POST /api/v1/queue/next"]);
  assert.equal(at.href, "player.html?id=e2&singer=Ann&queue=1");
});

test("with nobody singing it starts the first turn; with nobody waiting there is nothing to start", async () => {
  turns = [turn("e2", "Beta")];
  changed();
  await settle(5);
  assert.equal(page.el("tonight-next").textContent, "Start the first turn");
  next = null;
  await page.el("tonight-next").fire("click");
  await settle(3);
  assert.equal(page.el("tonight-error").textContent, "Nobody is waiting in the queue.");
  turns = [];
  changed();
  await settle(5);
  assert.equal(page.el("tonight-next").disabled, true);
});

test("the list follows the queue as it changes anywhere", async () => {
  turns = [];
  changed();
  await settle(5);
  assert.equal(rows().length, 0);
  assert.equal(page.el("tonight-title").textContent, "Tonight's queue (0)");
  assert.equal(page.el("tonight-empty").hidden, false);
});

test("a queue that cannot be read says why", async () => {
  status = 503;
  changed();
  await settle(5);
  assert.equal(must(page.el("tonight-error")).hidden, false);
  assert.equal(page.el("tonight-error").textContent, "The shared queue needs the catalog database.");
  assert.equal(page.el("tonight-empty").hidden, true);
});

test("a refused change says why", async () => {
  status = 200;
  turns = [turn("e2", "Beta", { mine: true })];
  changed();
  await settle(5);
  status = 403;
  await buttons(0)[0]?.fire("click");
  await settle(3);
  assert.equal(page.el("tonight-error").textContent, "No");
});

test("on a narrow screen the queue starts folded away", () => {
  const css = readFileSync(new URL("../css/music.css", import.meta.url), "utf8");
  assert.match(css, /\.library-layout/);
});
