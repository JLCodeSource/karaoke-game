// The "Check the notes" page for a signed-in host: saving and reverting go on the host's session, with no key.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { melodyWorld } from "./fake-melody.ts";
import { reply } from "./helpers.ts";

const { page } = melodyWorld({ search: "?id=s", dpr: 0 });
const original = [{ pitch: 60, start: 0, duration: 1 }];
const changes: [string, string | null][] = [];
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  if (url === "/api/v1/me") return reply({ player_id: "p", name: "Ann", host: true });
  if (url === "/songs/s") return reply({ title: "Solo" });
  const method = init?.method ?? "GET";
  if (method !== "GET") {
    changes.push([method, new Headers(init?.headers).get("X-API-Key")]);
    return method === "DELETE" ? new Response(null, { status: 204 }) : reply({});
  }
  return reply({ original, edited: null });
});
await import("../js/melody-page.js");
await settle(10);

test("a signed-in host is not asked for the API key", () => {
  assert.equal(page.el("api-key").hidden, true);
});

test("a host saves and reverts on the session, without a key", async () => {
  await page.el("save").fire("click");
  await settle(10);
  assert.equal(page.el("status").textContent, "Saved: the player now scores against these notes.");
  await page.el("revert").fire("click");
  await settle(10);
  assert.equal(page.el("status").textContent, "Back to the notes as they were extracted.");
  assert.deepEqual(changes, [
    ["PUT", null],
    ["DELETE", null],
  ]);
});
