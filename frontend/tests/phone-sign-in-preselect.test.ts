// A join code with a name on it fills the sign-in box's name field and signs nobody in.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal, settle } from "./fake-dom.ts";

const ids = ["sign-in-box", "signed-in", "account", "sign-out", "sign-in", "passkey-sign-in", "account-name", "account-password", "account-code-box", "account-code", "create", "sign-in-error", "start-mic", "stop", "recent-box", "recent", "forget-recent"];
const page = installPage(ids, { "account-name": "input", "account-password": "input", "account-code": "input" });
setGlobal("localStorage", { getItem: () => null, setItem: () => {}, removeItem: () => {} });
setGlobal("location", { hash: "#room=r1&token=t1&singer=Ann%20Lee" });
const sent: string[] = [];
setGlobal("fetch", async (path: string, init: { method?: string } = {}) => {
  sent.push(`${init.method ?? "GET"} ${path}`);
  return { ok: false, status: 401, json: async () => ({}) };
});

await import("../js/phone-sign-in.js");
await settle();

test("the preselected name is filled in, ready for that person's own credential", () => {
  assert.equal(page.el("account-name").value, "Ann Lee");
  assert.equal(page.el("sign-in").hidden, false);
  assert.deepEqual(sent, ["GET /api/v1/me"], "nothing was signed in");
});
