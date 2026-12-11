// The playing page is one page: the party screen is player.html in party mode, and tv.html, its old address, goes there.
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";

test("tv.html and player.html?mode=party are the same party screen; the player is the player", async ({ open }) => {
  const tv = await open("tv", { allow: SIGNED_OUT });
  await tv.page.goto("/tv.html?results=4");
  await expect(tv.page).toHaveURL(/\/player\.html\?mode=party&results=4$/);
  await expect(tv.page.locator("#tv-root")).toBeVisible();
  await expect(tv.page.locator("#tv-idle")).toBeVisible();
  await expect(tv.page.locator(".site-header")).toBeHidden();
  await expect(tv.page.locator("#roll")).toBeHidden();

  await tv.page.goto("/player.html?mode=party");
  await expect(tv.page.locator("#tv-root")).toBeVisible();
  await expect(tv.page.locator("#tv-idle")).toBeVisible();

  await tv.page.goto("/player.html?mock=1");
  await expect(tv.page.locator("#tv-root")).toBeHidden();
  await expect(tv.page.locator(".site-header")).toBeVisible();
  await expect(tv.page.locator("#roll")).toBeVisible();
});
