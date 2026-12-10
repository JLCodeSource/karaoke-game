import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { installHomePage } from "./fake-home.ts";
import { memoryStorage, reply } from "./helpers.ts";

const page = installHomePage();
setGlobal("sessionStorage", memoryStorage({}));
for (const id of ["has-lyrics", "has-pitch", "select-all"]) page.el(id).checked = false;
for (const id of ["missing-bar", "find-missing", "cancel-missing", "resume-missing"]) page.el(id).hidden = true; // as in the markup
const timers = manualTimers();

const run = (state: string, done: number) => ({ state, queued: 2, done, found: done, not_found: 0, failed: 0, remaining: 2 - done, paused_until: null });
let current: unknown = null;
let refuse = false;
const asked: string[] = [];
let listed = 0;
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  if (url.startsWith("/api/v1/find-missing")) {
    if (init?.method !== "POST") return reply({ online: true, run: current });
    asked.push(url);
    if (refuse) return reply({ detail: "Online lookups are switched off (ENRICH_ONLINE=0)" }, { status: 503 });
    current = run(url.endsWith("/cancel") ? "cancelled" : "running", 0);
    return reply({ online: true, run: current });
  }
  if (url.startsWith("/api/v1/songs")) return reply([]);
  if (url.startsWith("/api/v1/music/files")) {
    listed++;
    return reply({ configured: true, total: 0, files: [] });
  }
  return reply({ host: true, name: "h" });
});

await import("../js/home-page.js");
await settle(10);

const text = () => page.el("missing-status").textContent;
const shown = () => ["find-missing", "cancel-missing", "resume-missing"].filter((id) => !page.el(id).hidden);

test("a host can start it, follow it to the end, and the library is read again", async () => {
  assert.equal(page.el("missing-bar").hidden, false);
  assert.deepEqual(shown(), ["find-missing"]);
  await page.el("find-missing").fire("click");
  await settle(10);
  assert.deepEqual(asked, ["/api/v1/find-missing"]);
  assert.equal(text(), "Finding what's missing: 0 of 2 done, 0 found, 2 left.");
  assert.deepEqual(shown(), ["cancel-missing"]);
  const before = listed;
  current = run("done", 2);
  await timers.run();
  await settle(10);
  assert.equal(text(), "Done: 2 found, 0 not found, 0 failed.");
  assert.equal(listed, before + 1);
});

test("cancel and resume", async () => {
  asked.length = 0;
  await page.el("find-missing").fire("click");
  await settle(10);
  await page.el("cancel-missing").fire("click");
  await settle(10);
  assert.equal(text(), "Cancelled with 2 left: 0 found.");
  assert.deepEqual(shown(), ["find-missing", "resume-missing"]);
  await page.el("resume-missing").fire("click");
  await settle(10);
  assert.deepEqual(asked, ["/api/v1/find-missing", "/api/v1/find-missing/cancel", "/api/v1/find-missing/resume"]);
});

test("a refusal is shown in the server's own words", async () => {
  current = null;
  refuse = true;
  await timers.run();
  await settle(10);
  await page.el("find-missing").fire("click");
  await settle(10);
  assert.equal(text(), "Online lookups are switched off (ENRICH_ONLINE=0)");
});
