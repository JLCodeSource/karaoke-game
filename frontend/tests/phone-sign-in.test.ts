// Signing in on the phone page, before it joins: a name and password (with the code where the account has one), a new
// account, a passkey, or carry on as a guest.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal, settle } from "./fake-dom.ts";

const ids = ["sign-in-box", "signed-in", "account", "sign-out", "sign-in", "passkey-sign-in", "account-name", "account-password", "account-code-box", "account-code", "create", "sign-in-error", "start-mic", "stop", "recent-box", "recent", "forget-recent"];
const page = installPage(ids, { "account-name": "input", "account-password": "input", "account-code": "input" });
for (const id of ["sign-in-box", "signed-in", "account-code-box", "passkey-sign-in", "recent-box"]) page.el(id).hidden = true;

const stored = new Map<string, string>([["karaoke.guest", "claim-me"]]);
setGlobal("localStorage", { getItem: (k: string) => stored.get(k) ?? null, setItem: (k: string, v: string) => void stored.set(k, v), removeItem: (k: string) => void stored.delete(k) });
setGlobal("location", { hash: "#room=r1&token=t1" });
const sent: [string, string, unknown][] = [];
let me: { name: string; pending?: boolean; must_change_password?: boolean } | null = null;
const answer = (status: number, body: unknown) => ({ ok: status < 400, status, json: async () => body });
setGlobal("fetch", async (path: string, init: { method?: string; body?: string } = {}) => {
  const method = init.method ?? "GET";
  const body = init.body ? (JSON.parse(init.body) as Record<string, string>) : undefined;
  sent.push([method, path, body]);
  if (path === "/api/v1/me") return me ? answer(200, me) : answer(401, {});
  if (path === "/api/v1/me/claim") return answer(200, { claimed: 1 });
  if (method === "DELETE") return (me = null), answer(204, null);
  if (path === "/api/v1/sessions" && body?.["name"] === "Bea" && !body["code"]) return answer(401, { detail: { message: "Enter your code.", code_required: true } });
  if (body?.["password"] === "wrong") return answer(401, { detail: "Wrong name or password." });
  me = { name: body?.["name"] ?? "", pending: body?.["name"] === "Wes", must_change_password: body?.["name"] === "Rae" };
  return answer(200, me);
});

await import("../js/phone-sign-in.js");
await settle();

async function submit(name: string, password: string): Promise<void> {
  page.el("account-name").value = name;
  page.el("account-password").value = password;
  await page.el("sign-in").fire("submit");
  await settle();
}

async function notYou(): Promise<void> {
  await page.el("sign-out").fire("click");
  await settle();
}

test("a phone nobody is signed in on offers the form", () => {
  assert.equal(page.el("sign-in-box").hidden, false);
  assert.equal(page.el("sign-in").hidden, false);
  assert.equal(page.el("signed-in").hidden, true);
  assert.equal(page.el("passkey-sign-in").hidden, true); // this browser has no passkeys
});

test("a refused password says why", async () => {
  await submit("Ann", "wrong");
  assert.equal(page.el("sign-in-error").textContent, "Wrong name or password.");
  assert.equal(page.el("signed-in").hidden, true);
});

test("signing in names the singer, claims what they sang as a guest and forgets the password", async () => {
  await submit("Ann", "pw");
  assert.equal(page.el("signed-in").hidden, false);
  assert.equal(page.el("sign-in").hidden, true);
  assert.equal(page.el("account").textContent, "Ann");
  assert.equal(page.el("sign-in-error").textContent, "");
  assert.equal(page.el("account-password").value, "");
  assert.ok(sent.some(([, path]) => path === "/api/v1/me/claim"));
});

test("Not you? signs out and offers the form again", async () => {
  await notYou();
  assert.equal(page.el("sign-in").hidden, false);
  assert.equal(page.el("signed-in").hidden, true);
});

test("an account with two-step codes is asked for one", async () => {
  await submit("Bea", "pw");
  assert.equal(page.el("account-code-box").hidden, false);
  page.el("account-code").value = " 123456 ";
  await submit("Bea", "pw");
  assert.equal(page.el("account").textContent, "Bea");
  assert.deepEqual(sent.findLast(([, path]) => path === "/api/v1/sessions")?.[2], { name: "Bea", password: "pw", code: "123456" });
});

test("a new account can be made on the phone", async () => {
  await notYou();
  page.el("account-name").value = "Cat";
  page.el("account-password").value = "pw";
  await page.el("create").fire("click");
  await settle();
  assert.equal(page.el("account").textContent, "Cat");
  assert.ok(sent.some(([method, path]) => method === "POST" && path === "/api/v1/players"));
});

for (const [who, why] of [
  ["Wes", "Your account is waiting for an administrator's approval. You can sing as a guest meanwhile."],
  ["Rae", "Choose a new password on the Account page first. You can sing as a guest meanwhile."],
] as const) {
  test(`${who}, signed in but held back, is told why and not offered the form again`, async () => {
    await page.el("sign-out").fire("click");
    await settle();
    sent.length = 0;
    await submit(who, "pw");
    assert.equal(page.el("account").textContent, who);
    assert.equal(page.el("sign-in").hidden, true);
    assert.equal(page.el("sign-in-error").textContent, why);
    assert.ok(!sent.some(([, path]) => path === "/api/v1/me/claim"), "nothing is claimed for such an account");
  });
}

test("the box makes way once the phone joins, and comes back when it stops", async () => {
  await page.el("start-mic").fire("click");
  assert.equal(page.el("sign-in-box").hidden, true);
  await page.el("stop").fire("click");
  assert.equal(page.el("sign-in-box").hidden, false);
});

const offered = () => page.el("recent").children.map((button) => button.textContent);
async function signOut(): Promise<void> {
  await page.el("sign-out").fire("click");
  await settle();
}

test("the form offers the singers this phone has signed in, the latest first", async () => {
  stored.delete("phone-singers"); // whoever the tests above signed in
  for (const name of ["Ann", "Bea", "Cat"]) {
    page.el("account-code").value = "123456"; // Bea's account asks for one
    await signOut();
    await submit(name, "pw");
  }
  await signOut();
  assert.equal(page.el("recent-box").hidden, false);
  assert.deepEqual(offered(), ["Cat", "Bea", "Ann"]);
});

test("tapping a name fills it in, ready for the password", async () => {
  page.el("account-password").value = "someone else's";
  await page.el("recent").children[2]?.fire("click");
  assert.equal(page.el("account-name").value, "Ann");
  assert.equal(page.el("account-password").value, "");
  assert.equal(page.el("account-password").focused, 1);
  assert.equal(me, null, "a name alone signs nobody in");
});

test("each singer is kept once, and only the last five", async () => {
  for (const name of ["ann", "Dee", "Eve", "Fay"]) {
    await submit(name, "pw");
    await signOut();
  }
  assert.deepEqual(offered(), ["Fay", "Eve", "Dee", "ann", "Cat"]);
});

test("the names can be forgotten", async () => {
  await page.el("forget-recent").fire("click");
  assert.equal(page.el("recent-box").hidden, true);
  assert.deepEqual(offered(), []);
  assert.equal([...stored.values()].some((value) => value.includes("Fay")), false);
});
