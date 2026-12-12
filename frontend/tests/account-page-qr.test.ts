// The authenticator-app set-up on the account page: the server's QR code is shown as a checked node, and one with
// something that could run in it is not shown (the key to type is, so set-up still works).
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { reply } from "./helpers.ts";
import { ACCOUNT_IDS } from "./account-page-fake.ts";

const page = installPage(ACCOUNT_IDS, { name: "input", password: "input", code: "input", "totp-code": "input", "totp-off-code": "input", "delete-password": "input", "delete-code": "input", "delete-sure": "input" });
let qr = '<svg viewBox="0 0 33 33"><path d="M0 0h1v1z"/></svg>';
setGlobal("PublicKeyCredential", class {});
setGlobal("isSecureContext", true);
setGlobal("location", { search: "", href: "" });
setGlobal("navigator", { credentials: {} });
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  const method = init?.method ?? "GET";
  if (url === "/api/v1/me") return reply({ player_id: "p1", name: "Ann" });
  if (url === "/api/v1/me/totp" && method === "POST") return reply({ secret: "ABCD", uri: "otpauth://totp/x", qr_svg: qr });
  if (url === "/api/v1/me/totp") return reply({ state: "off" });
  if (url === "/api/v1/me/passkeys") return reply({ passkeys: [] });
  throw new Error(`unexpected ${method} ${url}`);
});
await import("../js/account-page.js");
await settle(5);

test("signed in, the page is titled for the account, not Sign in (design audit C1)", () => {
  assert.equal(page.el("heading").textContent, "Your account");
  assert.equal((page.document as { title?: string }).title, "Your account · Karaoke Knight");
});

test("the authenticator QR code is shown as an svg node", async () => {
  await page.el("totp-start").fire("click");
  assert.equal(page.el("totp-qr").children.length, 1);
  assert.equal(page.el("totp-qr").children[0]?.tagName, "svg");
  assert.equal(page.el("totp-secret").textContent, "ABCD");
});

test("setting it up scrolls the QR code and the code field up the screen (a phone shows the nav above them)", async () => {
  page.el("totp-setup").scrolled.length = 0;
  await page.el("totp-start").fire("click");
  assert.deepEqual(page.el("totp-setup").scrolled, [{ block: "start" }]);
});

test("an authenticator QR code with a script in it is not shown, and the key still is", async () => {
  qr = '<svg><a href="javascript:alert(1)"><path d="M0 0"/></a></svg>';
  page.el("totp-qr").replaceChildren();
  await page.el("totp-start").fire("click");
  assert.deepEqual(page.el("totp-qr").nodes, []);
  assert.equal(page.el("totp-qr").innerHTML, "", "nothing went in as markup either");
  assert.equal(page.el("totp-secret").textContent, "ABCD");
  assert.equal(page.el("totp-setup").hidden, false);
});
