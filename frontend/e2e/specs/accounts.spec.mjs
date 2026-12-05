// Player accounts on the account page, under the page policy Caddy sends: sign up, an authenticator app set up from its
// QR code (read from the screen as a phone would), a passkey on Chrome's virtual authenticator, signing out and back in
// each way, lock-out after failed sign-ins, and one browser's session staying out of another's. Ported from passkeys.mjs
// and totp-qr.mjs.
import { createHmac } from "node:crypto";
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";
import { policy } from "../static.mjs";
import { decodeQrIn } from "../qr.mjs";

/** Serve `context`'s pages under the production policy: the stack has no Caddy in front, so add its header here. */
async function underPolicy(context) {
  await context.route("**/*", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, headers: { ...response.headers(), "content-security-policy": policy } });
  });
}

/** Chrome's virtual authenticator on `page`, standing in for a phone's or laptop's passkey store. */
async function virtualAuthenticator(context, page) {
  const cdp = await context.newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: { protocol: "ctap2", transport: "internal", hasResidentKey: true, hasUserVerification: true, isUserVerified: true },
  });
}

/** The code an authenticator app shows for the otpauth:// `uri` at `step` (30 s steps): RFC 6238 with SHA-1, 6 digits. */
function totpCode(uri, step = Math.floor(Date.now() / 30_000)) {
  const secret = new URL(uri).searchParams.get("secret");
  const bits = [...secret.replace(/=+$/, "").toUpperCase()].map((c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0")).join("");
  const key = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const mac = createHmac("sha1", key).update(counter).digest();
  const at = mac[mac.length - 1] & 0xf;
  return String((mac.readUInt32BE(at) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

const randomName = (who) => `${who} ${Math.random().toString(16).slice(2, 8)}`;
const randomPassword = () => `pw-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;

/** Fill the account form on `page` and press `button` ("#create" or "#sign-in"). */
async function submit(page, button, { name, password }) {
  await page.locator("#name").fill(name);
  await page.locator("#password").fill(password);
  await page.locator(button).click();
}

async function expectSignedInAs(page, name) {
  await expect(page.locator("#signed-in")).toBeVisible();
  await expect(page.locator("#me")).toHaveText(name);
}

async function signOut(page) {
  await page.locator("#sign-out").click();
  await expect(page.locator("#form")).toBeVisible();
  await expect(page.locator("#signed-in")).toBeHidden();
}

test("a new player signs up, adds a passkey, and signs back in with it and with the password", async ({ open }) => {
  const { context, page } = await open("host", { allow: SIGNED_OUT });
  await underPolicy(context);
  await virtualAuthenticator(context, page);
  const account = { name: randomName("Passkey Singer"), password: randomPassword() };

  await page.goto("/account.html");
  await submit(page, "#create", account);
  await expectSignedInAs(page, account.name);

  await page.locator("#passkey-add").click();
  await expect(page.locator("#passkey-message")).toHaveText(/^Added/);
  await expect(page.locator("#passkey-list li")).toHaveCount(1);

  await signOut(page);
  await page.locator("#passkey-sign-in").click();
  await expectSignedInAs(page, account.name);

  await signOut(page);
  await submit(page, "#sign-in", account);
  await expectSignedInAs(page, account.name);
});

for (const role of ["host", "phone"]) {
  test(`the authenticator app is set up from the QR code on a ${role}'s screen, then asked for at sign-in`, async ({ open }) => {
    const { context, page } = await open(role, { allow: [...SIGNED_OUT, /^401 POST \/api\/v1\/sessions$/] });
    await underPolicy(context);
    const account = { name: randomName("Code Singer"), password: randomPassword() };
    await page.goto("/account.html");
    await submit(page, "#create", account);
    await expectSignedInAs(page, account.name);

    const started = page.waitForResponse((r) => r.request().method() === "POST" && new URL(r.url()).pathname === "/api/v1/me/totp");
    await page.locator("#totp-start").click();
    const { uri, secret } = await (await started).json();
    await expect(page.locator("#totp-setup")).toBeVisible();
    await expect(page.locator("#totp-secret")).toHaveText(secret);

    // the code is whole, on screen, square and big enough to scan, and a phone reads the setup link from it
    const qr = page.locator("#totp-qr svg");
    const box = await qr.boundingBox();
    const view = page.viewportSize();
    expect(Math.abs(box.width - box.height), "the QR code is square").toBeLessThanOrEqual(1);
    expect(box.width, "the QR code is big enough to scan").toBeGreaterThanOrEqual(220);
    expect(box.x >= 0 && box.y >= 0 && box.x + box.width <= view.width && box.y + box.height <= view.height, "the QR code is on screen").toBe(true);
    const scanned = await decodeQrIn(qr);
    expect(scanned, "what the QR code says").toBe(uri);

    const step = Math.floor(Date.now() / 30_000);
    await page.locator("#totp-code").fill(totpCode(scanned, step));
    await page.locator("#totp-confirm").click();
    await expect(page.locator("#totp-message")).toHaveText("Switched on.");
    await expect(page.locator("#totp-on")).toBeVisible();

    // the password alone is not enough now: the form asks for the app's code, and takes the next one (a used code is not)
    await signOut(page);
    await submit(page, "#sign-in", account);
    await expect(page.locator("#code-box")).toBeVisible();
    await expect(page.locator("#signed-in")).toBeHidden();
    await page.locator("#code").fill(totpCode(scanned, step + 1));
    await page.locator("#sign-in").click();
    await expectSignedInAs(page, account.name);
  });
}

test("a name is locked out after ten wrong passwords, even for the right one", async ({ open, seed }) => {
  // From its own address (as Caddy forwards a player's), so the lock on this address does not reach the other tests
  const { context, page } = await open("host", { allow: [...SIGNED_OUT, /^401 POST \/api\/v1\/sessions$/, /^429 POST \/api\/v1\/sessions$/, /status of 429/] });
  await context.setExtraHTTPHeaders({ "x-forwarded-for": "192.0.2.10" });
  await underPolicy(context);
  const account = await seed.account(context, "Locked Singer");
  await context.clearCookies();

  await page.goto("/account.html");
  for (let i = 1; i <= 10; i += 1) {
    await submit(page, "#sign-in", { ...account, password: `wrong-${i}` });
    await expect(page.locator("#error")).toHaveText(/wrong name or password/i);
  }
  await submit(page, "#sign-in", account);
  await expect(page.locator("#error")).toHaveText(/too many failed attempts/i);
  await expect(page.locator("#signed-in")).toBeHidden();

  // a player at another address is not caught by it
  const elsewhere = await open("host");
  const other = await seed.account(elsewhere.context, "Free Singer");
  await elsewhere.context.clearCookies();
  const res = await elsewhere.context.request.post("/api/v1/sessions", { data: other });
  expect(res.status(), `sign-in from another address: ${await res.text()}`).toBe(200);
});

test("one browser's session is not another's: the second, signed out, sees none of the first's account", async ({ open, seed }) => {
  const first = await open("host");
  const second = await open("host", { allow: SIGNED_OUT });
  await underPolicy(first.context);
  await underPolicy(second.context);
  const account = await seed.account(first.context, "Private Singer");
  await first.page.goto("/account.html");
  await expectSignedInAs(first.page, account.name);

  await second.page.goto("/account.html");
  await expect(second.page.locator("#form")).toBeVisible();
  await expect(second.page.locator("#signed-in")).toBeHidden();
  await expect(second.page.locator("#me")).not.toHaveText(account.name);
  for (const path of ["/api/v1/me", "/api/v1/me/totp", "/api/v1/me/passkeys", "/api/v1/me/performances"]) {
    expect((await second.context.request.get(path)).status(), `${path} for the second browser`).toBe(401);
  }
  // and the first is still signed in: the second browser's visit changed nothing for it
  expect((await first.context.request.get("/api/v1/me")).status()).toBe(200);
});
