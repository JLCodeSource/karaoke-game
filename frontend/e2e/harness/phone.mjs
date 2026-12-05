// A phone as the microphone: the TV's player opens a room (its "Use phone" box), and phones open its join link.
import { expect } from "@playwright/test";

/** What the TV's phone box says while it waits for a phone. */
export const TV_WAITING = "Scan with your phone's camera, then tap Start microphone.";

/** Open `song` in the player on `page` and its phone box: the room the server opened ({room, player_token, join_url, qr_svg}). */
export async function openPhoneBox(page, song) {
  await page.goto(`/player.html?id=${song}`);
  await expect(page.locator("#player")).toBeVisible();
  const opened = page.waitForResponse((r) => r.url().endsWith("/api/v1/phone/rooms") && r.request().method() === "POST");
  await page.locator("#phone").click();
  const room = await (await opened).json();
  await expect(page.locator("#phone-box")).toBeVisible();
  await expect(page.locator("#phone-status")).toHaveText(TV_WAITING);
  return room;
}

/** The join link names the LAN address phones use; a test's phones reach the stack where the test does, by its path. */
export const joinPath = (joinUrl) => `${new URL(joinUrl).pathname}${new URL(joinUrl).hash}`;
