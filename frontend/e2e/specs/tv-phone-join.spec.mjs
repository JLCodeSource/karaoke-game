// The example multi-device test: the player on the TV opens a phone room, a phone joins it from the join link and sings
// into it with the fake microphone, and both screens say they are connected.
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";
import { joinPhone } from "../harness/phone.mjs";

test("a phone joins the TV's player and its microphone reaches it", async ({ open, seed }) => {
  const song = await seed.song("Harness Test Tune");
  const tv = await open("tv", { allow: SIGNED_OUT });
  const phone = await open("phone");

  await tv.page.goto(`/player.html?id=${song}`);
  await expect(tv.page.locator("#player")).toBeVisible();
  const opened = tv.page.waitForResponse((r) => r.url().endsWith("/api/v1/phone/rooms") && r.request().method() === "POST");
  await tv.page.locator("#phone").click();
  const { join_url: joinUrl } = await (await opened).json();
  await expect(tv.page.locator("#phone-box")).toBeVisible();
  await expect(tv.page.locator("#phone-status")).toHaveText(/Scan with your phone/);

  await joinPhone(phone.page, tv.page, joinUrl);
});
