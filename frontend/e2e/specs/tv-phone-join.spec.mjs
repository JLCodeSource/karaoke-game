// The example multi-device test: the player on the TV opens a phone room, a phone joins it from the join link and sings
// into it with the fake microphone, and both screens say they are connected.
import { test, expect } from "../harness/fixtures.mjs";

test("a phone joins the TV's player and its microphone reaches it", async ({ open, seed }) => {
  const song = await seed.song("Harness Test Tune");
  // signed out: the player asks who is signed in, and is told nobody is
  const tv = await open("tv", { allow: [/^401 GET \/api\/v1\/me$/, /status of 401/] });
  const phone = await open("phone");

  await tv.page.goto(`/player.html?id=${song}`);
  await expect(tv.page.locator("#player")).toBeVisible();
  const opened = tv.page.waitForResponse((r) => r.url().endsWith("/api/v1/phone/rooms") && r.request().method() === "POST");
  await tv.page.locator("#phone").click();
  const { join_url: joinUrl } = await (await opened).json();
  await expect(tv.page.locator("#phone-box")).toBeVisible();
  await expect(tv.page.locator("#phone-status")).toHaveText(/Scan with your phone/);

  // The join link names the LAN address phones use; this phone reaches the stack where the test does
  const link = new URL(joinUrl);
  await phone.page.goto(`${link.pathname}${link.hash}`);
  await phone.page.locator("#start-mic").tap();
  await expect(phone.page.locator("#status")).toHaveText(/^Connected/);
  await expect(tv.page.locator("#phone-status")).toHaveText("Phone connected.");
});
