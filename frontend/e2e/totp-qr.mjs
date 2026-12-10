// The authenticator-app QR on the account page, end to end in Chromium: the whole code must be on screen, big enough
// to scan, and a QR decoder must read the same otpauth link the API sent. Checked at desktop and at phone width.
// Needs the game running with a database at GAME_URL (default http://localhost:8000).
import { chromium } from "playwright";
import { expectQr } from "./harness/qr.mjs";

const base = process.env.GAME_URL ?? "http://localhost:8000";
const browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL || undefined });
const errors = [];
const fail = (message) => errors.push(message);

for (const [label, width] of [["desktop", 1280], ["phone", 360]]) {
  const context = await browser.newContext({ viewport: { width, height: 800 }, deviceScaleFactor: 2 });
  const page = await context.newPage();
  page.on("pageerror", (e) => fail(`${label}: page error ${e.message}`));
  await page.goto(`${base}/account.html`);
  await page.fill("#name", `QR Tester ${label} ${Date.now() % 100000}`);
  await page.fill("#password", `test-${crypto.randomUUID()}`);
  await page.click("#create");
  await page.waitForSelector("#signed-in:not([hidden])");

  const answer = page.waitForResponse((r) => r.url().endsWith("/api/v1/me/totp") && r.request().method() === "POST");
  await page.click("#totp-start");
  const { uri, secret } = await (await answer).json();
  await page.waitForSelector("#totp-setup:not([hidden])");

  if ((await page.textContent("#totp-secret")) !== secret) fail(`${label}: the key to type by hand is missing`);
  await expectQr(page.locator("#totp-qr svg"), page.viewportSize(), { minWidth: 220, expected: uri, what: label })
    .then(() => console.log(`${label}: QR decodes to the otpauth link`), (e) => fail(e.message));
  await context.close();
}
await browser.close();
if (errors.length) throw new Error(errors.join("\n"));
console.log("TOTP QR OK");
