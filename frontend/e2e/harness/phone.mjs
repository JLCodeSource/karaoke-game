// A singer's phone joining the TV's phone room, for the browser tests that sing from a phone.
import { expect } from "@playwright/test";

/** Join the room from `phone` (a page) with the TV's join link and start its microphone; wait until the phone and
 * the player (`player`, the TV's song frame or page) both say it is connected. The join link names the LAN address
 * phones use; the phone reaches the stack where the test does, so only its path and secret are kept. */
export async function joinPhone(phone, player, joinUrl) {
  const link = new URL(joinUrl);
  await phone.goto(`${link.pathname}${link.hash}`);
  await phone.locator("#start-mic").tap();
  await expect(phone.locator("#status")).toHaveText(/^Connected/);
  await expect(player.locator("#phone-status")).toHaveText("Phone connected.");
}
