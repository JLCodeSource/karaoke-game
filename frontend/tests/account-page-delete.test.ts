// "Delete my account" on the account page: a clear warning, a confirmation step, the proof (password, authenticator
// code or passkey), and back to the sign-in form once it is done (karaoke-security-account-deletion).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { reply } from "./helpers.ts";

const IDS = [
  "signed-in", "form", "me", "claimed", "sign-out", "passkeys-box", "passkey-list", "passkey-add", "passkey-message", "passkey-sign-in",
  "totp-off", "totp-start", "totp-setup", "totp-qr", "totp-secret", "totp-code", "totp-confirm", "totp-on", "totp-off-code", "totp-remove", "totp-message",
  "name", "password", "code-box", "code", "create", "error",
  "delete-start", "delete-confirm", "delete-password", "delete-code-box", "delete-code", "delete-sure", "delete-go", "delete-cancel",
  "delete-passkey", "delete-message",
];
const html = readFileSync(new URL("../account.html", import.meta.url), "utf8");

test("account.html has every element the page script and this test use, and a plain warning", () => {
  for (const id of IDS) assert.match(html, new RegExp(`id="${id}"`), id);
  const warning = html.slice(html.indexOf('id="delete-start"') - 700, html.indexOf('id="delete-start"'));
  assert.match(warning, /cannot be undone/i);
  assert.match(warning, /recordings/i);
  assert.match(html, /<button[^>]*id="delete-go"[^>]*disabled/, "confirming stays off until the box is ticked");
});

const page = installPage(IDS, {
  name: "input", password: "input", code: "input", "totp-code": "input", "totp-off-code": "input",
  "delete-password": "input", "delete-code": "input", "delete-sure": "input",
  "sign-out": "button", create: "button", "delete-start": "button", "delete-go": "button", "delete-cancel": "button", "delete-passkey": "button",
});
const PLAYER = { player_id: "p1", name: "Ann" };
let signedIn = true;
let passkeys: { id: string; created_at: string }[] = [];
const deleteAnswers: [number, unknown][] = [];
const sent: string[] = [];
const bodies: Record<string, unknown>[] = [];
setGlobal("PublicKeyCredential", class {});
setGlobal("isSecureContext", true);
setGlobal("location", { search: "", href: "" });
setGlobal("navigator", {
  credentials: {
    get: async () => ({ id: "BAUG", rawId: new Uint8Array([4]).buffer, type: "public-key", response: { clientDataJSON: new Uint8Array([1]).buffer, authenticatorData: new Uint8Array([2]).buffer, signature: new Uint8Array([3]).buffer } }),
  },
});
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  const method = init?.method ?? "GET";
  sent.push(`${method} ${url}`);
  if (init?.body) bodies.push(JSON.parse(String(init.body)));
  if (url === "/api/v1/me" && method === "GET") return signedIn ? reply(PLAYER) : reply({ detail: "Not signed in" }, { status: 401 });
  if (url === "/api/v1/me/totp") return reply({ state: "off" });
  if (url === "/api/v1/me/passkeys") return reply({ passkeys });
  if (url === "/api/v1/players") {
    signedIn = true;
    return reply(PLAYER, { status: 201 });
  }
  if (url === "/api/v1/me" && method === "DELETE") {
    const [status, json] = deleteAnswers.shift() ?? [500, {}];
    if (status === 204) signedIn = false;
    return status === 204 ? new Response(null, { status }) : reply(json, { status });
  }
  if (url === "/api/v1/me/delete/options") return reply({ challenge: "AQID", allowCredentials: [{ type: "public-key", id: "BAUG" }] });
  if (url === "/api/v1/me/delete/passkey") {
    signedIn = false;
    return new Response(null, { status: 204 });
  }
  throw new Error(`unexpected ${method} ${url}`);
});

await import("../js/account-page.js");
await settle(5);

const el = (id: string) => page.el(id);
const deletes = () => sent.filter((s) => s === "DELETE /api/v1/me").length;
const tick = async (id: string, ticked: boolean) => {
  el(id).checked = ticked;
  await el(id).fire("change");
};

test("deleting starts closed: only the button and its warning show", () => {
  assert.equal(el("signed-in").hidden, false);
  assert.equal(el("delete-confirm").hidden, true);
  assert.equal(el("delete-start").hidden, false);
});

test("starting asks for the password and a ticked box, and nothing is sent until both are given", async () => {
  await el("delete-start").fire("click");
  assert.equal(el("delete-confirm").hidden, false);
  assert.equal(el("delete-start").hidden, true);
  await tick("delete-sure", false);
  assert.equal(el("delete-go").disabled, true);
  el("delete-password").value = "a long password";
  await el("delete-go").fire("click");
  await settle();
  assert.equal(deletes(), 0, "the box is not ticked");
  await tick("delete-sure", true);
  assert.equal(el("delete-go").disabled, false);
});

test("keeping the account closes the step and forgets what was typed", async () => {
  await el("delete-cancel").fire("click");
  assert.equal(el("delete-confirm").hidden, true);
  assert.equal(el("delete-start").hidden, false);
  assert.equal(el("delete-password").value, "");
  assert.equal(el("delete-sure").checked, false);
});

test("a wrong password shows the server's reason and keeps the player signed in", async () => {
  await el("delete-start").fire("click");
  el("delete-password").value = "wrong";
  await tick("delete-sure", true);
  deleteAnswers.push([403, { detail: "Wrong password" }]);
  await el("delete-go").fire("click");
  await settle();
  assert.match(el("delete-message").textContent, /Wrong password/);
  assert.equal(el("signed-in").hidden, false);
  assert.equal(el("delete-confirm").hidden, false, "they can try again");
});

test("an account with an authenticator app is asked for its code, then deleted, and the sign-in form returns", async () => {
  el("delete-password").value = "a long password";
  deleteAnswers.push([403, { detail: { message: "Enter the code from your authenticator app", code_required: true } }]);
  await el("delete-go").fire("click");
  await settle();
  assert.equal(el("delete-code-box").hidden, false);
  assert.equal(el("delete-code").focused, 1);

  el("delete-code").value = " 123456 ";
  deleteAnswers.push([204, null]);
  await el("delete-go").fire("click");
  await settle(8);
  assert.deepEqual(bodies.at(-1), { password: "a long password", code: "123456" });
  assert.equal(el("signed-in").hidden, true);
  assert.equal(el("form").hidden, false);
  assert.match(el("error").textContent, /account .*deleted/i);
  assert.equal(el("delete-password").value, "", "the password is not left in the page");
});

test("a player with a passkey can confirm with it instead of the password", async () => {
  passkeys = [{ id: "row1", created_at: "2026-11-01T10:00:00Z" }];
  el("name").value = "Ann";
  el("password").value = "a long password";
  await el("create").fire("click");
  await settle(8);
  assert.equal(el("signed-in").hidden, false);
  assert.equal(el("delete-passkey").hidden, false);

  await el("delete-start").fire("click");
  await tick("delete-sure", true);
  await el("delete-passkey").fire("click");
  await settle(8);
  assert.deepEqual(sent.slice(-4, -2), ["POST /api/v1/me/delete/options", "POST /api/v1/me/delete/passkey"]);
  assert.equal(el("signed-in").hidden, true);
  assert.equal(el("form").hidden, false);
});

test("without a passkey the passkey button is not offered", async () => {
  passkeys = [];
  el("password").value = "a long password";
  await el("create").fire("click");
  await settle(8);
  assert.equal(el("delete-passkey").hidden, true);
});
