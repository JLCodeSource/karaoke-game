// The TV's QR code for the phone remote, and the remote on a phone, on the real stack. A QR code must be whole (inside the
// screen, square, not cropped), big enough to scan across a room, and read as the address the TV prints under it; the
// remote must fit a phone: no sideways scroll, every button big enough for a thumb.
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";
import { expectQr } from "../harness/qr.mjs";
import { oneNote } from "../harness/wav.mjs";

/** Check the QR code in `selector` on `page` reads as `expected` and is at least `minWidth` px wide. */
const checkQr = (page, selector, minWidth, expected, what) => expectQr(page.locator(`${selector} svg`), page.viewportSize(), { minWidth, expected, what });

test("the TV's remote QR code scans to its address, on a TV and on a small one's start screen", async ({ open }) => {
  const tv = await open("tv-hd", { allow: SIGNED_OUT });
  await tv.page.goto("/tv.html");
  if (await tv.page.locator("#tv-start-box").isVisible()) await tv.page.locator("#tv-start").click();
  await expect(tv.page.locator("#tv-remote-link")).toHaveText(/^https?:\/\/.+\/remote\.html$/);
  const remoteUrl = await tv.page.locator("#tv-remote-link").textContent();
  await checkQr(tv.page, "#tv-qr", 150, remoteUrl, "tv 1280x720");
  // the stack serves http: the TV says the phone's microphone and camera need HTTPS
  await expect(tv.page.locator("#tv-remote-note")).toBeVisible();
  await expect(tv.page.locator("#tv-remote-note")).toHaveText(/HTTPS.*microphone and camera/);

  // a small TV whose browser wants one press before it plays sound: the Start the night screen carries the code too
  const small = await open("tv-small", { allow: SIGNED_OUT });
  await small.page.addInitScript(() => { navigator.getAutoplayPolicy = () => "disallowed"; });
  await small.page.goto("/tv.html");
  await expect(small.page.locator("#tv-start-box")).toBeVisible();
  await expect(small.page.locator("#tv-start-link")).toHaveText(remoteUrl);
  await checkQr(small.page, "#tv-start-qr", 200, remoteUrl, "start screen 800x600");
  await small.page.locator("#tv-start").click();
  await expect(small.page.locator("#tv-start-box")).toBeHidden();
  await checkQr(small.page, "#tv-qr", 100, remoteUrl, "tv 800x600");
});

test("the remote fits a phone: no sideways scroll, one line per turn, thumb-sized targets", async ({ open, seed }) => {
  const title = "Night One Note A";
  await seed.song(title, oneNote());
  const remote = await open("remote", { allow: SIGNED_OUT });
  await remote.page.goto("/remote.html");
  await remote.page.locator("#remote-singers").fill("Eve");
  await remote.page.locator(`#remote-results li:has-text("${title}") button:has-text("Add")`).click();
  const mine = remote.page.locator('#remote-queue li:has-text("Eve")');
  await expect(mine.locator("button").first()).toBeVisible();

  expect(await remote.page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth), "the remote scrolls sideways").toBe(false);
  const rowHeight = await mine.first().evaluate((li) => li.getBoundingClientRect().height);
  expect(rowHeight, "a queue row wraps its buttons onto a second line").toBeLessThanOrEqual(70);
  const small = await remote.page.$$eval("button, input", (els) => els.filter((e) => e.offsetParent && e.type !== "checkbox" && e.getBoundingClientRect().height < 44).map((e) => e.id || e.textContent));
  expect(small, "touch targets under 44 px").toEqual([]);

  // tidy: the guest takes their turn off again (the stack is shared by the run's tests)
  await mine.first().locator('button[aria-label^="Remove"]').click();
  await expect(mine).toHaveCount(0);
});
