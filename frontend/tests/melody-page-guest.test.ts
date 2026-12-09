// The "Check the notes" page without a host's session: saving and reverting say to sign in as a host, and send nothing.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { melodyWorld } from "./fake-melody.ts";
import { reply } from "./helpers.ts";

const { page } = melodyWorld({ search: "?id=s", dpr: 0 });
const changes: string[] = [];
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  if (url === "/api/v1/me") return reply({}, { status: 401 });
  if (url === "/songs/s") return reply({ title: "Solo" });
  const method = init?.method ?? "GET";
  if (method !== "GET") changes.push(method);
  return reply({ original: [{ pitch: 60, start: 0, duration: 1 }], edited: { notes: [] } });
});
await import("../js/melody-page.js");
await settle(10);

test("saving without a host session says to sign in as a host, with a link, and sends nothing", async () => {
  await page.el("save").fire("click");
  assert.match(page.el("status").textContent, /^Sign in as a host to save corrections\./);
  assert.equal(page.el("status").children[0]?.href, "account.html");
  await page.el("revert").fire("click");
  assert.match(page.el("status").textContent, /^Sign in as a host to revert the notes\./);
  assert.deepEqual(changes, []);
});
