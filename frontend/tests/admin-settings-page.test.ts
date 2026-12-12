// The Admin page's settings (karaoke-admin-settings): the AcoustID key can be saved, replaced and removed, and the page
// only ever says whether one is set.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { missingIds, reply } from "./helpers.ts";

const IDS = ["settings", "acoustid-state", "acoustid-key", "acoustid-save", "acoustid-remove", "settings-message", "renaming-allowed", "renaming-state"];

test("admin.html has every element the settings script uses, and loads it", () => {
  const html = readFileSync(new URL("../admin.html", import.meta.url), "utf8");
  assert.deepEqual(missingIds(html, IDS), []);
  assert.match(html, /src="js\/admin-settings-page\.js"/);
});

let state: { set: boolean; source: string | null } = { set: false, source: null };
let renaming = { allowed: false, read_only: false };
let refuse: [number, string] | null = [401, "Sign in as an administrator"];
const sent: [string, unknown][] = [];
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  const method = init?.method ?? "GET";
  if (refuse) return reply({ detail: refuse[1] }, { status: refuse[0] });
  if (method === "GET") return reply({ acoustid_key: state, renaming });
  const body = init?.body ? JSON.parse(String(init.body)) : null;
  sent.push([`${method} ${url}`, body]);
  if (url.endsWith("/renaming")) {
    renaming = { ...renaming, allowed: body.allowed };
    return new Response(null, { status: 204 });
  }
  state = method === "PUT" ? { set: true, source: "app" } : { set: false, source: null };
  return new Response(null, { status: 204 });
});

const page = installPage(IDS, { "acoustid-key": "input", "renaming-allowed": "input" });
const el = (id: string) => page.el(id);
const { showSettings } = await import("../js/admin-settings-page.js");
await settle(5);

test("anyone but an administrator sees no settings", () => {
  assert.equal(el("settings").hidden, true);
});

test("with no key, it says so and offers to save one", async () => {
  refuse = null;
  await showSettings();
  assert.equal(el("settings").hidden, false);
  assert.equal(el("acoustid-state").textContent, "Not set.");
  assert.equal(el("acoustid-save").textContent, "Save key");
  assert.equal(el("acoustid-remove").hidden, true);
});

test("saving sends the key, empties the box and offers to replace or remove it", async () => {
  el("acoustid-key").value = " invented-key ";
  await el("acoustid-save").fire("click");
  await settle(5);
  assert.deepEqual(sent.pop(), ["PUT /api/v1/admin/settings/acoustid-key", { key: "invented-key" }]);
  assert.equal(el("acoustid-key").value, "");
  assert.equal(el("acoustid-state").textContent, "Set.");
  assert.equal(el("acoustid-save").textContent, "Replace key");
  assert.equal(el("acoustid-remove").hidden, false);
});

test("removing asks the server to forget it", async () => {
  await el("acoustid-remove").fire("click");
  await settle(5);
  assert.deepEqual(sent.pop(), ["DELETE /api/v1/admin/settings/acoustid-key", null]);
  assert.equal(el("acoustid-state").textContent, "Not set.");
});

test("an empty box sends nothing", async () => {
  el("acoustid-key").value = "  ";
  await el("acoustid-save").fire("click");
  await settle(5);
  assert.equal(sent.length, 0);
  assert.equal(el("settings-message").textContent, "Enter the key first.");
});

test("a key from .env is named as such", async () => {
  state = { set: true, source: "env" };
  await showSettings();
  assert.equal(el("acoustid-state").textContent, "Set in .env (ACOUSTID_KEY). A key saved here is used instead.");
  assert.equal(el("acoustid-remove").hidden, true);
});

test("a refused change shows the reason", async () => {
  refuse = [409, "Set KARAOKE_API_KEY first: it encrypts stored secrets"];
  el("acoustid-key").value = "invented-key";
  await el("acoustid-save").fire("click");
  await settle(5);
  assert.match(el("settings-message").textContent, /Set KARAOKE_API_KEY first/);
});

test("renaming starts off, says so, and an administrator can allow it", async () => {
  refuse = null;
  await showSettings();
  assert.equal(el("renaming-allowed").checked, false);
  assert.match(el("renaming-state").textContent, /off/i);
  el("renaming-allowed").checked = true;
  await el("renaming-allowed").fire("change");
  await settle(5);
  assert.deepEqual(sent.pop(), ["PUT /api/v1/admin/settings/renaming", { allowed: true }]);
  assert.equal(el("renaming-allowed").checked, true);
  assert.match(el("renaming-state").textContent, /on/i);
});

test("a read-only mount is named as the reason renaming cannot work", async () => {
  renaming = { allowed: true, read_only: true };
  await showSettings();
  assert.match(el("renaming-state").textContent, /MUSIC_READ_ONLY=true/);
  assert.equal(el("renaming-allowed").disabled, true);
  renaming = { allowed: false, read_only: false };
});
