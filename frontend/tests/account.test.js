import { test } from "node:test";
import assert from "node:assert/strict";
import { createAccount, signIn, signOut, whoAmI } from "../js/account.js";

function fake(responses) {
  const calls = [];
  const fetchImpl = async (url, init) => {
    calls.push([init.method, url, init.body ? JSON.parse(init.body) : undefined, init.credentials]);
    const [status, json] = responses.shift();
    return { status, ok: status < 300, json: async () => json };
  };
  return { calls, fetchImpl };
}

test("who am I: the player, or null when not signed in or unavailable", async () => {
  assert.deepEqual(await whoAmI(fake([[200, { player_id: "p", name: "Ann" }]])), { player_id: "p", name: "Ann" });
  assert.equal(await whoAmI(fake([[401, { detail: "Not signed in" }]])), null);
  assert.equal(await whoAmI(fake([[503, {}]])), null);
});

test("create, sign in and out send the right requests with the cookie", async () => {
  const f = fake([[201, { name: "Ann" }], [200, { name: "Ann" }], [204, null]]);
  await createAccount("Ann", "a long password", f);
  await signIn("Ann", "a long password", f);
  assert.equal(await signOut(f), null);
  assert.deepEqual(f.calls.map(([m, u]) => [m, u]), [["POST", "/api/v1/players"], ["POST", "/api/v1/sessions"], ["DELETE", "/api/v1/sessions"]]);
  assert.deepEqual(f.calls[0][2], { name: "Ann", password: "a long password" });
  assert.ok(f.calls.every((c) => c[3] === "same-origin"));
});

test("the server's reason is passed on", async () => {
  await assert.rejects(signIn("Ann", "x", fake([[401, { detail: "Wrong name or password" }]])), /Wrong name or password/);
  await assert.rejects(createAccount("Ann", "x", fake([[409, { detail: "That name is taken" }]])), (err) => err.status === 409);
});
