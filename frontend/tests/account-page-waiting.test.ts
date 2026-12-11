// A new account that waits for approval, and one whose password was reset (karaoke-admin-role): the account page says
// which, keeps nothing for either, and takes the new password. Every other page treats such an account as a guest.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { reply } from "./helpers.ts";
import { ACCOUNT_IDS } from "./account-page-fake.ts";

const page = installPage(ACCOUNT_IDS, {
  name: "input", password: "input", code: "input", "totp-code": "input", "totp-off-code": "input",
  "delete-password": "input", "delete-code": "input", "delete-sure": "input",
  "current-password": "input", "new-password": "input", "sign-out": "button",
});
let me: Record<string, unknown> = { player_id: "p1", name: "Ann", pending: true };
const sent: string[] = [];
const bodies: unknown[] = [];
const answers: [number, unknown][] = [];
setGlobal("location", { search: "", href: "" });
const stored = new Map([["karaoke.guest", "claim-token"]]);
setGlobal("localStorage", { getItem: () => stored.get("karaoke.guest") ?? null, setItem: () => {}, removeItem: () => {} });
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  const method = init?.method ?? "GET";
  sent.push(`${method} ${url}`);
  if (url === "/api/v1/me") return reply(me);
  if (url === "/api/v1/sessions") return new Response(null, { status: 204 }); // sign out: the page then looks again
  if (url === "/api/v1/me/totp") return reply({ state: "off" });
  if (url === "/api/v1/me/passkeys") return reply({ passkeys: [] });
  if (url === "/api/v1/me/password") {
    bodies.push(JSON.parse(String(init?.body)));
    const [status, json] = answers.shift() ?? [500, {}];
    if (status !== 204) return reply(json, { status });
    me = { player_id: "p1", name: "Ann" };
    return new Response(null, { status });
  }
  throw new Error(`unexpected ${method} ${url}`);
});

const { whoAmI, signedInAccount } = await import("../js/account.js");
await import("../js/account-page.js");
await settle(5);
const el = (id: string) => page.el(id);

test("a waiting account is told so, and its guest scores stay where they are", () => {
  assert.equal(el("waiting").hidden, false);
  assert.equal(el("new-password-box").hidden, true);
  assert.equal(el("signed-in").hidden, false);
  assert.ok(!sent.includes("POST /api/v1/me/claim"));
  assert.equal(el("passkeys-box").hidden, true, "no passkeys in this browser");
});

test("to every other page a waiting or reset account is a guest", async () => {
  assert.equal(await whoAmI(), null);
  assert.equal((await signedInAccount())?.name, "Ann");
});

test("a reset password is replaced with one of the player's own", async () => {
  me = { player_id: "p1", name: "Ann", must_change_password: true };
  await el("sign-out").fire("click");
  await settle(5);
  assert.equal(el("waiting").hidden, true);
  assert.equal(el("new-password-box").hidden, false);

  el("current-password").value = "temporary";
  el("new-password").value = "short";
  answers.push([422, { detail: "The password needs at least 10 characters" }]);
  await el("new-password-form").fire("submit");
  await settle(5);
  assert.match(el("new-password-error").textContent, /at least 10/);

  el("new-password").value = "a long new password";
  answers.push([204, null]);
  await el("new-password-form").fire("submit");
  await settle(8);
  assert.deepEqual(bodies.at(-1), { current_password: "temporary", password: "a long new password" });
  assert.equal(el("new-password-box").hidden, true);
  assert.equal(el("new-password").value, "", "the password is not left in the page");
});
