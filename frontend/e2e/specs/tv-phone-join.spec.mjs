// The example multi-device test: the player on the TV opens a phone room, a phone joins it from the join link and sings
// into it with the fake microphone, and both screens say they are connected.
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";
import { joinPath, openPhoneBox } from "../harness/phone.mjs";

test("a phone joins the TV's player and its microphone reaches it", async ({ open, seed }) => {
  const song = await seed.song("Harness Test Tune");
  const tv = await open("tv", { allow: SIGNED_OUT });
  const phone = await open("phone");

  const { join_url: joinUrl } = await openPhoneBox(tv.page, song);
  await phone.page.goto(joinPath(joinUrl));
  await phone.page.locator("#start-mic").tap();
  await expect(phone.page.locator("#status")).toHaveText(/^Connected/);
  await expect(tv.page.locator("#phone-status")).toHaveText("Phone connected.");
});
