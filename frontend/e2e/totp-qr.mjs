// The authenticator-app QR on the account page, end to end in Chromium: the whole code must be on screen, big enough
// to scan, and a QR decoder must read the same otpauth link the API sent. Checked at desktop and at phone width.
// Needs the game running with a database at GAME_URL (default http://localhost:8000).
import { chromium } from "playwright";
import jsQR from "jsqr";
import { PNG } from "pngjs";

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

  const box = await page.locator("#totp-qr svg").boundingBox();
  const viewport = page.viewportSize();
  console.log(`${label}: QR drawn at ${box.width}x${box.height}px`);
  if (Math.abs(box.width - box.height) > 1) fail(`${label}: QR is not square (${box.width}x${box.height})`);
  if (box.width < 220) fail(`${label}: QR is too small to scan comfortably (${box.width}px)`);
  if (box.x < 0 || box.x + box.width > viewport.width) fail(`${label}: QR runs off the side of the screen`);
  if ((await page.textContent("#totp-secret")) !== secret) fail(`${label}: the key to type by hand is missing`);

  const png = PNG.sync.read(await page.locator("#totp-qr svg").screenshot());
  const read = jsQR(new Uint8ClampedArray(png.data), png.width, png.height);
  if (!read) fail(`${label}: no QR code could be read from the screenshot (cropped?)`);
  else if (read.data !== uri) fail(`${label}: QR says ${read.data}, the API sent ${uri}`);
  else console.log(`${label}: QR decodes to the otpauth link`);
  await context.close();
}
await browser.close();
if (errors.length) throw new Error(errors.join("\n"));
console.log("TOTP QR OK");
