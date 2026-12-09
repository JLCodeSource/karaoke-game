import { test } from "node:test";
import assert from "node:assert/strict";
import { AccountError, confirmTotp, createAccount, deleteAccount, deleteAccountWithPasskey, isHost, removeTotp, signIn, signOut, startTotp, totpState, whoAmI } from "../js/account.js";
import { must, reply } from "./helpers.ts";

type Call = [method: string | undefined, url: string, body: Record<string, unknown> | undefined, credentials: RequestCredentials | undefined];

function fake(responses: [number, unknown][]): { calls: Call[]; fetchImpl: typeof fetch } {
  const calls: Call[] = [];
  const fetchImpl: typeof fetch = async (url, init) => {
    calls.push([init?.method, String(url), init?.body ? JSON.parse(String(init.body)) : undefined, init?.credentials]);
    const [status, json] = must(responses.shift());
    return reply(json, { status });
  };
  return { calls, fetchImpl };
}

test("who am I: the player, or null when not signed in or unavailable", async () => {
  assert.deepEqual(await whoAmI(fake([[200, { player_id: "p", name: "Ann" }]])), { player_id: "p", name: "Ann" });
  assert.equal(await whoAmI(fake([[401, { detail: "Not signed in" }]])), null);
  assert.equal(await whoAmI(fake([[503, {}]])), null);
});

test("is host: only when /me says this session has host powers", async () => {
  assert.equal(await isHost(fake([[200, { player_id: "p", name: "Ann", host: true }]])), true);
  assert.equal(await isHost(fake([[200, { player_id: "p", name: "Bob", host: false }]])), false);
  assert.equal(await isHost(fake([[200, { player_id: "p", name: "Old server" }]])), false);
  assert.equal(await isHost(fake([[401, { detail: "Not signed in" }]])), false);
});

test("create, sign in and out send the right requests with the cookie", async () => {
  const f = fake([[201, { name: "Ann" }], [200, { name: "Ann" }], [204, null]]);
  await createAccount("Ann", "a long password", f);
  await signIn("Ann", "a long password", f);
  assert.equal(await signOut(f), null);
  assert.deepEqual(f.calls.map(([m, u]) => [m, u]), [["POST", "/api/v1/players"], ["POST", "/api/v1/sessions"], ["DELETE", "/api/v1/sessions"]]);
  assert.deepEqual(f.calls[0]?.[2], { name: "Ann", password: "a long password" });
  assert.ok(f.calls.every((c) => c[3] === "same-origin"));
});

test("the server's reason is passed on", async () => {
  await assert.rejects(signIn("Ann", "x", fake([[401, { detail: "Wrong name or password" }]])), /Wrong name or password/);
  await assert.rejects(createAccount("Ann", "x", fake([[409, { detail: "That name is taken" }]])), (err: AccountError) => err.status === 409);
});

test("a refused request whose detail is a list of field errors says what each field needs", async () => {
  const fields = [
    { type: "string_too_short", loc: ["body", "name"], msg: "String should have at least 1 character" },
    { type: "string_too_long", loc: ["body", "password"], msg: "String should have at most 1024 characters" },
  ];
  await assert.rejects(createAccount("", "x", fake([[422, { detail: fields }]])), (err: AccountError) => err.status === 422 && err.message === "name: String should have at least 1 character; password: String should have at most 1024 characters");
});

test("a refused request with no readable detail still says the status", async () => {
  await assert.rejects(signIn("Ann", "x", fake([[500, {}]])), /Request failed \(500\)/);
  await assert.rejects(signIn("Ann", "x", fake([[422, { detail: [] }]])), /Request failed \(422\)/);
});

test("a sign-in that needs an app code says so", async () => {
  const f = fake([[401, { detail: { message: "Enter the code from your authenticator app", code_required: true } }], [200, { name: "Ann" }]]);
  await assert.rejects(signIn("Ann", "a long password", f), (err: AccountError) => err.codeRequired && /authenticator/.test(err.message));
  await signIn("Ann", "a long password", { ...f, code: "123456" });
  assert.deepEqual(f.calls[1]?.[2], { name: "Ann", password: "a long password", code: "123456" });
});

test("authenticator app settings", async () => {
  const f = fake([[200, { state: "off" }], [200, { secret: "S", uri: "otpauth://x", qr_svg: "<svg/>" }], [200, { state: "on" }], [200, { state: "off" }]]);
  assert.equal(await totpState(f), "off");
  assert.equal((await startTotp(f))["secret"], "S");
  await confirmTotp("123456", f);
  await removeTotp("654321", f);
  assert.deepEqual(f.calls.map(([m, u]) => `${m} ${u}`), ["GET /api/v1/me/totp", "POST /api/v1/me/totp", "POST /api/v1/me/totp/confirm", "POST /api/v1/me/totp/remove"]);
  assert.deepEqual(f.calls[2]?.[2], { code: "123456" });
});

test("base64url round trip, as WebAuthn uses it", async () => {
  const { fromBase64url, toBase64url } = await import("../js/account.js");
  const bytes = new Uint8Array([0, 251, 255, 62, 63, 1]);
  const text = toBase64url(bytes.buffer);
  assert.equal(text, "APv_Pj8B");
  assert.deepEqual(new Uint8Array(fromBase64url(text)), bytes);
});

test("options become browser options, and the answer becomes JSON", async () => {
  const { creationOptions, credentialJson, requestOptions, toBase64url } = await import("../js/account.js");
  const created = creationOptions({ challenge: "AAEC", user: { id: "AwQ", name: "Ann" }, excludeCredentials: [{ id: "BQY", type: "public-key" }], rp: { id: "localhost" } } as unknown as PublicKeyCredentialCreationOptionsJSON);
  assert.deepEqual([...new Uint8Array(created.challenge as ArrayBuffer)], [0, 1, 2]);
  assert.deepEqual([...new Uint8Array(created.user.id as ArrayBuffer)], [3, 4]);
  assert.deepEqual([...new Uint8Array(must(created.excludeCredentials?.[0]).id as ArrayBuffer)], [5, 6]);
  assert.equal(requestOptions({ challenge: "AAEC" } as PublicKeyCredentialRequestOptionsJSON).allowCredentials?.length, 0);
  const buf = (n: number): ArrayBuffer => new Uint8Array([n]).buffer;
  const answer = credentialJson({ id: "x", rawId: buf(9), type: "public-key", response: { clientDataJSON: buf(1), authenticatorData: buf(2), signature: buf(3), userHandle: buf(4) } } as unknown as PublicKeyCredential);
  assert.deepEqual(answer.response, { clientDataJSON: toBase64url(buf(1)), authenticatorData: "Ag", signature: "Aw", userHandle: "BA" });
  assert.equal(answer.rawId, "CQ");
});

test("adding and signing in with a passkey go through the device", async () => {
  const { addPasskey, signInWithPasskey } = await import("../js/account.js");
  const buf = (n: number): ArrayBuffer => new Uint8Array([n]).buffer;
  const f = fake([[200, { challenge: "AAEC", user: { id: "AwQ", name: "Ann" } }], [200, { passkeys: [{ id: "p1" }] }], [200, { challenge: "AAEC" }], [200, { name: "Ann" }]]);
  const device = {
    create: async ({ publicKey }: { publicKey: unknown }) => ({ id: "c", rawId: buf(7), type: "public-key", response: { clientDataJSON: buf(1), attestationObject: buf(2), getTransports: () => ["internal"] }, seen: publicKey }),
    get: async () => ({ id: "c", rawId: buf(7), type: "public-key", response: { clientDataJSON: buf(1), authenticatorData: buf(2), signature: buf(3), userHandle: null } }),
  } as unknown as CredentialsContainer;
  await addPasskey({ ...f, credentials: device });
  assert.equal((await signInWithPasskey({ ...f, credentials: device }))?.name, "Ann");
  assert.deepEqual(f.calls.map(([m, u]) => `${m} ${u}`), ["POST /api/v1/me/passkeys/options", "POST /api/v1/me/passkeys", "POST /api/v1/passkeys/options", "POST /api/v1/passkeys/sign-in"]);
  assert.equal(((f.calls[1]?.[2]?.["credential"] as { response: { attestationObject: string } }).response).attestationObject, "Ag");
});

test("deleting the account sends the password (and the app's code) as a DELETE of /me", async () => {
  const f = fake([[204, null], [204, null]]);
  assert.equal(await deleteAccount("a long password", f), null);
  await deleteAccount("a long password", { ...f, code: "123456" });
  assert.deepEqual(f.calls.map(([m, u]) => `${m} ${u}`), ["DELETE /api/v1/me", "DELETE /api/v1/me"]);
  assert.deepEqual(f.calls[0]?.[2], { password: "a long password" });
  assert.deepEqual(f.calls[1]?.[2], { password: "a long password", code: "123456" });
  assert.ok(f.calls.every((c) => c[3] === "same-origin"));
});

test("a deletion that needs an app code says so, and a wrong password is the server's message", async () => {
  const f = fake([[403, { detail: { message: "Enter the code from your authenticator app", code_required: true } }], [403, { detail: "Wrong password" }]]);
  await assert.rejects(deleteAccount("a long password", f), (err: AccountError) => err.codeRequired && err.status === 403);
  await assert.rejects(deleteAccount("nope", f), /Wrong password/);
});

test("deleting with a passkey asks for a challenge, has the device answer it, and sends the answer", async () => {
  const f = fake([[200, { challenge: "AQID", allowCredentials: [{ type: "public-key", id: "BAUG" }] }], [204, null]]);
  const asked: PublicKeyCredentialRequestOptions[] = [];
  const credentials = {
    get: async ({ publicKey }: { publicKey: PublicKeyCredentialRequestOptions }) => {
      asked.push(publicKey);
      return {
        id: "BAUG",
        rawId: new Uint8Array([4, 5, 6]).buffer,
        type: "public-key",
        response: { clientDataJSON: new Uint8Array([1]).buffer, authenticatorData: new Uint8Array([2]).buffer, signature: new Uint8Array([3]).buffer },
      };
    },
  } as unknown as CredentialsContainer;
  assert.equal(await deleteAccountWithPasskey({ ...f, credentials }), null);
  assert.deepEqual(f.calls.map(([m, u]) => `${m} ${u}`), ["POST /api/v1/me/delete/options", "POST /api/v1/me/delete/passkey"]);
  assert.deepEqual(Array.from(new Uint8Array(asked[0]?.challenge as ArrayBuffer)), [1, 2, 3]);
  const sent = f.calls[1]?.[2] as { credential: { id: string; rawId: string; response: { signature: string } } };
  assert.equal(sent.credential.rawId, "BAUG");
  assert.equal(sent.credential.response.signature, "Aw");
});

test("with no way to ask the device, deleting with a passkey says so and sends nothing more", async () => {
  const f = fake([[200, { challenge: "AQID" }]]);
  await assert.rejects(deleteAccountWithPasskey({ ...f, credentials: undefined }), /cannot confirm with a passkey/);
  assert.equal(f.calls.length, 1);
});
