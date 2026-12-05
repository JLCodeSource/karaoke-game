// The player's built-in demo (player.html?mock=1&fakemic=1): an invented song and a pretend singer in the page itself, no
// song from the server. It plays, follows the lyrics and scores the pretend singer, under the app's page policy.
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";

test("the player's demo plays, follows the lyrics and scores a pretend singer", async ({ open }) => {
  const { page } = await open("host", { allow: SIGNED_OUT });
  await page.goto("/player.html?mock=1&fakemic=1");
  await expect(page.locator("#player")).toBeVisible();
  await page.locator("#play").click();
  await expect.poll(async () => Number(await page.locator("#roll").getAttribute("data-time")), { message: "the playhead moves" }).toBeGreaterThan(1);
  await expect(page.locator(".lyric-line.active"), "a lyric line is lit").toHaveCount(1);
  await expect.poll(async () => Number(await page.locator("#score").textContent()), { message: "the pretend singer scores well", timeout: 10_000 }).toBeGreaterThan(30);
});
