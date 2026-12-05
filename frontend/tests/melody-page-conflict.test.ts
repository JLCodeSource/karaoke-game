// The "Check the notes" page when two hosts have it open: each save and revert names the version of the corrections the
// page last had (If-Match), and a page that is behind someone else's save is told so rather than overwriting it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { melodyWorld } from "./fake-melody.ts";
import { reply } from "./helpers.ts";

const { page } = melodyWorld({ search: "?id=s", dpr: 0 });
const original = [{ pitch: 60, start: 0, duration: 1 }];
/** The server's side: the corrections' version, and the If-Match each change arrived with. */
const server = { version: "original", saves: 0, sent: [] as [string, string | null][] };
const STALE = "Someone else saved this song's notes after you opened them. Reload to see their changes.";
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  if (url === "/api/v1/me") return reply({ player_id: "p", name: "Ann", host: true });
  if (url === "/songs/s") return reply({ title: "Solo" });
  const method = init?.method ?? "GET";
  if (method === "GET") return reply({ original, edited: server.version === "original" ? null : original, version: server.version });
  const ifMatch = new Headers(init?.headers).get("If-Match");
  server.sent.push([method, ifMatch]);
  if (ifMatch !== null && ifMatch !== server.version) return reply({ detail: STALE }, { status: 412 });
  if (method === "DELETE") {
    server.version = "original";
    return new Response(null, { status: 204 });
  }
  server.version = `v${++server.saves}`;
  return reply({ notes: 1, version: server.version });
});
await import("../js/melody-page.js");
await settle(10);

const NOT_SAVED = "Not saved: someone else saved this song's notes after you opened this page. Reload to see their changes.";
const NOT_REVERTED = "Not reverted: someone else saved this song's notes after you opened this page. Reload to see their changes.";

async function click(id: string): Promise<void> {
  await page.el(id).fire("click");
  await settle(10);
}

test("each save names the version the page has: the one it opened, then the one its own save made", async () => {
  await click("save");
  await click("save");
  assert.deepEqual([...server.sent], [
    ["PUT", "original"],
    ["PUT", "v1"],
  ]);
  assert.equal(page.el("status").textContent, "Saved: the player now scores against these notes.");
});

test("a save after someone else's is refused and explained, and theirs stands", async () => {
  server.version = "someone-else";
  await click("save");
  assert.deepEqual(server.sent.at(-1), ["PUT", "v2"]);
  assert.equal(page.el("status").textContent, NOT_SAVED);
  assert.equal(server.version, "someone-else", "their save stands");
});

test("a revert after someone else's save is refused and explained too", async () => {
  await click("revert");
  assert.deepEqual(server.sent.at(-1), ["DELETE", "v2"]);
  assert.equal(page.el("status").textContent, NOT_REVERTED);
  assert.equal(page.el("revert").hidden, false, "nothing was reverted");
});

test("a revert from a current page goes through, and the next save names the version it fetched", async () => {
  server.version = "v2"; // as if the host had reloaded to the latest corrections
  await click("revert");
  assert.equal(page.el("status").textContent, "Back to the notes as they were extracted.");
  await click("save");
  assert.deepEqual(server.sent.slice(-2), [
    ["DELETE", "v2"],
    ["PUT", "original"],
  ]);
});
