// The Admin page (admin.html, karaoke-admin-role): every account with its role, status and last sign-in, and what an
// administrator can do to it. Anything that cannot be undone asks first.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { installPage, setGlobal, settle, type FakeElement } from "./fake-dom.ts";
import { missingIds, reply } from "./helpers.ts";

const IDS = ["signed-out", "accounts", "players", "message", "temporary", "temporary-name", "temporary-password"];

test("admin.html has every element the page script uses", () => {
  assert.deepEqual(missingIds(readFileSync(new URL("../admin.html", import.meta.url), "utf8"), IDS), []);
});

type Row = Record<string, unknown>;
const account = (name: string, fields: Row = {}): Row => ({
  player_id: `id-${name}`, name, role: "player", status: "active", second_factor: false, last_sign_in: null, ...fields,
});
const everyone = [
  account("Pia", { status: "pending" }),
  account("Dee", { status: "disabled" }),
  account("Hal", { role: "host", second_factor: true, last_sign_in: "2026-12-01T10:00:00Z" }),
  account("Root", { role: "admin", second_factor: true }),
  account("Una"),
];
const sent: string[] = [];
let answer: [number, unknown] = [204, null];
let listing: [number, unknown] = [401, { detail: "Sign in as an administrator" }];
let agreed = true;
const asked: string[] = [];
setGlobal("confirm", (question: string) => {
  asked.push(question);
  return agreed;
});
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  const method = init?.method ?? "GET";
  if (url === "/api/v1/admin/players" && method === "GET") {
    const [status, json] = listing;
    return reply(json, { status });
  }
  sent.push(`${method} ${url}`);
  const [status, json] = answer;
  return status === 204 ? new Response(null, { status }) : reply(json, { status });
});

const page = installPage(IDS, {});
const el = (id: string) => page.el(id);
const { showAccounts } = await import("../js/admin-page.js");
await settle(5);

const rows = (): FakeElement[] => el("players").children;
const row = (name: string): FakeElement => {
  const found = rows().find((li) => li.children[0]?.textContent === name);
  assert.ok(found, `no row for ${name}`);
  return found;
};
const buttons = (name: string): string[] => row(name).children.filter((c) => c.tagName === "BUTTON").map((b) => b.textContent);
async function press(name: string, text: string): Promise<void> {
  const button = row(name).children.find((c) => c.textContent === text);
  assert.ok(button, `${name} has no ${text} button`);
  await button.fire("click");
  await settle(5);
}

test("anyone but an administrator is told to sign in", () => {
  assert.equal(el("signed-out").hidden, false);
  assert.equal(el("accounts").hidden, true);
});

test("each account shows its role, status and last sign-in, with the buttons that fit it", async () => {
  listing = [200, { players: everyone }];
  await showAccounts();
  assert.equal(el("signed-out").hidden, true);
  assert.match(row("Pia").textContent, /Player · waiting for approval · never signed in/);
  assert.match(row("Hal").textContent, /Host · active · last signed in .*2026/);
  assert.deepEqual(buttons("Pia"), ["Approve", "Refuse", "Disable", "Reset password", "Delete"]);
  assert.deepEqual(buttons("Dee"), ["Enable", "Make host", "Reset password", "Delete"]);
  assert.deepEqual(buttons("Hal"), ["Disable", "Remove host", "Reset password", "Remove second factor", "Delete"]);
  assert.deepEqual(buttons("Root"), ["Disable", "Remove administrator", "Reset password", "Remove second factor", "Delete"]);
  assert.deepEqual(buttons("Una"), ["Disable", "Make host", "Reset password", "Delete"]);
});

test("each button sends its change for that account", async () => {
  const presses: [string, string, string][] = [
    ["Pia", "Approve", "POST /api/v1/admin/players/id-Pia/approve"],
    ["Pia", "Refuse", "POST /api/v1/admin/players/id-Pia/refuse"],
    ["Una", "Disable", "POST /api/v1/admin/players/id-Una/disable"],
    ["Dee", "Enable", "POST /api/v1/admin/players/id-Dee/enable"],
    ["Una", "Make host", "POST /api/v1/admin/players/id-Una/host"],
    ["Hal", "Remove host", "DELETE /api/v1/admin/players/id-Hal/host"],
    ["Root", "Remove administrator", "DELETE /api/v1/admin/players/id-Root/admin"],
    ["Hal", "Remove second factor", "DELETE /api/v1/admin/players/id-Hal/second-factor"],
    ["Una", "Delete", "DELETE /api/v1/admin/players/id-Una"],
  ];
  for (const [name, text, request] of presses) {
    await press(name, text);
    assert.equal(sent.at(-1), request);
  }
});

test("what cannot be undone asks first, and saying no sends nothing", async () => {
  agreed = false;
  const before = sent.length;
  for (const text of ["Refuse", "Reset password", "Delete"]) await press("Pia", text);
  await press("Hal", "Remove second factor");
  await press("Root", "Remove administrator");
  assert.equal(sent.length, before);
  assert.match(asked.at(-3) ?? "", /Delete Pia/);
  agreed = true;
});

test("a reset password is shown once, with whose it is", async () => {
  answer = [200, { password: "a-temporary-one" }];
  await press("Una", "Reset password");
  assert.equal(el("temporary").hidden, false);
  assert.equal(el("temporary-name").textContent, "Una");
  assert.equal(el("temporary-password").textContent, "a-temporary-one");
});

test("a refusal is shown in the server's words", async () => {
  answer = [409, { detail: "This is the only administrator left" }];
  await press("Root", "Disable");
  assert.match(el("message").textContent, /only administrator/);
});
