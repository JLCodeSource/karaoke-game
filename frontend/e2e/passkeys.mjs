// Passkeys end to end in Chromium, with Chrome's virtual authenticator standing in for a phone's or laptop's.
// Needs the game running with a database at GAME_URL (default http://localhost:8000).
// The pages load under the policy Caddy sends in production (csp.txt): the live game has none of its own, so it is added
// to each response here, and a violation is a console error that fails the run.
import { chromium } from "playwright";
import { policy } from "./static.mjs";
import { until } from "./poll.mjs";

const base = process.env.GAME_URL ?? "http://localhost:8000";
const browser = await chromium.launch();
const page = await browser.newPage();
const cdp = await page.context().newCDPSession(page);
await cdp.send("WebAuthn.enable");
await cdp.send("WebAuthn.addVirtualAuthenticator", {
  options: { protocol: "ctap2", transport: "internal", hasResidentKey: true, hasUserVerification: true, isUserVerified: true },
});
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
await page.route("**/*", async (route) => {
  const response = await route.fetch();
  await route.fulfill({ response, headers: { ...response.headers(), "content-security-policy": policy } });
});

const name = `Passkey Tester ${Date.now() % 100000}`;
const password = `test-${crypto.randomUUID()}`;
await page.goto(`${base}/account.html`);
await page.fill("#name", name);
await page.fill("#password", password);
await page.click("#create");
await page.waitForSelector("#signed-in:not([hidden])");
await page.click("#passkey-add");
await until(page, () => document.querySelectorAll("#passkey-list li").length === 1);
console.log("passkey added:", await page.textContent("#passkey-message"));

await page.click("#sign-out");
await page.waitForSelector("#form:not([hidden])");
await page.click("#passkey-sign-in");
await page.waitForSelector("#signed-in:not([hidden])");
const me = await page.textContent("#me");
console.log("signed in with the passkey as:", me);
if (me !== name) throw new Error(`signed in as ${me}, expected ${name}`);
if (errors.length) throw new Error(`page errors: ${errors.join(" | ")}`);
await browser.close();
console.log("PASSKEYS OK");
