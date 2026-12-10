// The TV's QR code for the phone remote, and the remote on a phone, on the real stack. A QR code must be whole (inside the
// screen, square, not cropped), big enough to scan across a room, and read as the address the TV prints under it; the
// remote must fit a phone: no sideways scroll, every button big enough for a thumb.
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";
import { expectQr } from "../harness/qr.mjs";
import { held, oneNote } from "../harness/wav.mjs";
import { queueSong } from "../harness/queue.mjs";
import { joinPhone } from "../harness/phone.mjs";

/** Where Disconnect leaves a phone or laptop: the app's home page. */
const HOME = /\/$|\/index\.html/;

/** Check the QR code in `selector` on `page` reads as `expected` and is at least `minWidth` px wide. */
const checkQr = (page, selector, minWidth, expected, what) => expectQr(page.locator(`${selector} svg`), page.viewportSize(), { minWidth, expected, what });

test("the TV's one unprompted code scans to the remote's address, and the start screen carries none", async ({ open }) => {
  const tv = await open("tv-hd", { allow: SIGNED_OUT });
  // a TV whose browser lets it play sound: no Start the night screen can arrive late and cover the code being read
  await tv.page.addInitScript(() => { navigator.getAutoplayPolicy = () => "allowed"; });
  await tv.page.goto("/tv.html");
  await expect(tv.page.locator("#tv-start-box")).toBeHidden();
  await expect(tv.page.locator("#tv-remote-link")).toHaveText(/^https?:\/\/.+\/remote\.html$/);
  const remoteUrl = await tv.page.locator("#tv-remote-link").textContent();
  await checkQr(tv.page, "#tv-qr", 100, remoteUrl, "tv 1280x720");
  await expect(tv.page.locator(".qr svg"), "no other code on the idle TV").toHaveCount(1);
  // the stack serves http: the TV says the phone's microphone and camera need HTTPS
  await expect(tv.page.locator("#tv-remote-note")).toBeVisible();
  await expect(tv.page.locator("#tv-remote-note")).toHaveText(/HTTPS.*microphone and camera/);

  // a small TV whose browser wants one press before it plays sound: the Start the night screen carries no code
  const small = await open("tv-small", { allow: SIGNED_OUT });
  await small.page.addInitScript(() => { navigator.getAutoplayPolicy = () => "disallowed"; });
  await small.page.goto("/tv.html");
  await expect(small.page.locator("#tv-start-box")).toBeVisible();
  await expect(small.page.locator("#tv-start-box .qr")).toHaveCount(0);
  await small.page.locator("#tv-start").click();
  await expect(small.page.locator("#tv-start-box")).toBeHidden();
  await checkQr(small.page, "#tv-qr", 100, remoteUrl, "tv 800x600");
});

test("connect a remote, add a mic, a phone joins, disconnect: the TV shows a code only when one is needed", async ({ open, seed }) => {
  const title = "Night One Note A";
  await seed.song(title, oneNote());
  const tv = await open("tv-hd", { allow: SIGNED_OUT });
  // a TV whose browser lets it play sound: no Start the night screen can arrive late and cover what is checked
  await tv.page.addInitScript(() => { navigator.getAutoplayPolicy = () => "allowed"; });
  const roomsOpened = [];
  tv.page.on("response", (r) => r.request().method() === "POST" && r.url().endsWith("/api/v1/phone/rooms") && roomsOpened.push(r));
  await tv.page.goto("/tv.html?results=120");
  const join = tv.page.locator("#tv-join-status");
  await expect(tv.page.locator("#tv-remote-code")).toBeVisible();
  await expect(join).toHaveText(/connect a remote/i);
  // the link is filled in once the TV knows its address: wait for it, as the first test does, before reading it
  await expect(tv.page.locator("#tv-remote-link")).toHaveText(/^https?:\/\/.+\/remote\.html$/);
  const remotePath = new URL(await tv.page.locator("#tv-remote-link").textContent()).pathname;

  // a remote connects: its code goes, and the TV says so
  const remote = await open("remote", { allow: SIGNED_OUT });
  await remote.page.goto(remotePath);
  await expect(tv.page.locator("#tv-remote-code")).toBeHidden();
  await expect(join).toHaveText(/remote connected/i);

  // a song plays; no mic code shows by itself
  await queueSong(remote.page, title, "Eve");
  await remote.page.locator("#remote-next").click();
  if (await tv.page.locator("#tv-start-box").isVisible()) await tv.page.locator("#tv-start").click();
  const player = tv.page.frameLocator("#tv-frame");
  await expect(tv.page.locator("#tv-who")).toHaveText("Eve");
  await expect.poll(() => roomsOpened.length, { message: "the TV opens the night's phone room" }).toBe(1);
  await expect(player.locator("#phone-box"), "no mic code unprompted").toBeHidden();

  // add a mic: a fresh mic code shows on the TV, and a phone joins with it
  await remote.page.locator("#remote-add-mic").click();
  await expect(remote.page.locator("#remote-notice")).toContainText("code is on the TV");
  await expect(player.locator("#phone-box")).toBeVisible();
  await expect(join).toHaveText(/add a mic/i);
  await expect.poll(() => roomsOpened.length, { message: "asking opens a fresh room" }).toBe(2);
  const { join_url: joinUrl } = await roomsOpened[1].json();
  const phone = await open("phone", { allow: SIGNED_OUT, mic: held() });
  await joinPhone(phone.page, player, joinUrl);
  await expect(player.locator("#phone-box"), "the code goes when the phone joins").toBeHidden();
  await expect(join).toHaveText(/mic connected/i);

  // the phone disconnects: back to the app, and the TV does not bring the code back by itself
  await phone.page.locator("#disconnect").click();
  await expect(phone.page).toHaveURL(HOME);
  await expect(player.locator("#phone-status")).not.toHaveText("Phone connected.");
  await expect(player.locator("#phone-box")).toBeHidden();

  // the last remote disconnects: back to the app, and the connect-a-remote code comes back
  await remote.page.locator("#remote-disconnect").click();
  await expect(remote.page).toHaveURL(HOME);
  await expect(tv.page.locator("#tv-remote-code")).toBeVisible();
  await expect(join).toHaveText(/remote disconnected/i);
});

test("the remote fits a phone: no sideways scroll, one line per turn, thumb-sized targets", async ({ open, seed }) => {
  const title = "Night One Note A";
  await seed.song(title, oneNote());
  const remote = await open("remote", { allow: SIGNED_OUT });
  await remote.page.goto("/remote.html");
  await queueSong(remote.page, title, "Eve");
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

test("during a song with no host signed in, the join card and its code stay on the screen", async ({ open, seed }) => {
  const title = "Night One Note B";
  await seed.song(title, oneNote());
  const tv = await open("tv-hd", { allow: SIGNED_OUT });
  await tv.page.addInitScript(() => { navigator.getAutoplayPolicy = () => "allowed"; });
  await tv.page.goto("/tv.html");
  await expect(tv.page.locator("#tv-remote-link")).toHaveText(/\/remote\.html$/);
  const remote = await open("remote", { allow: SIGNED_OUT });
  await remote.page.goto(new URL(await tv.page.locator("#tv-remote-link").textContent()).pathname);
  await queueSong(remote.page, title, "Eve");
  await remote.page.locator("#remote-next").click();
  if (await tv.page.locator("#tv-start-box").isVisible()) await tv.page.locator("#tv-start").click();
  await expect(tv.page.locator("#tv-who")).toHaveText("Eve");
  await expect(tv.page.locator("#tv-no-host"), "the note waits until the song is over").toBeHidden();
  for (const [width, height] of [[1280, 720], [1920, 1080]]) {
    await tv.page.setViewportSize({ width, height });
    await expect(tv.page.locator(".join"), `${width}x${height}`).toBeInViewport({ ratio: 1 });
  }
});
