// A phone that comes back to its kept seat has no code in its address, and can still sign in before it joins again.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal, settle } from "./fake-dom.ts";

const ids = ["sign-in-box", "signed-in", "account", "sign-out", "sign-in", "passkey-sign-in", "account-name", "account-password", "account-code-box", "account-code", "create", "sign-in-error", "start-mic", "stop", "recent-box", "recent", "forget-recent"];
const page = installPage(ids, { "account-name": "input", "account-password": "input", "account-code": "input" });
page.el("sign-in-box").hidden = true;
const kept = JSON.stringify({ room: "r1", token: "t1", secret: "s1", seen: Date.now() });
setGlobal("localStorage", { getItem: (k: string) => (k === "phone-rejoin" ? kept : null), setItem: () => {}, removeItem: () => {} });
setGlobal("location", { hash: "" });
setGlobal("fetch", async () => ({ ok: false, status: 401, json: async () => ({}) }));

await import("../js/phone-sign-in.js");
await settle();

test("the kept seat's phone is offered the sign-in", () => {
  assert.equal(page.el("sign-in-box").hidden, false);
  assert.equal(page.el("sign-in").hidden, false);
});
