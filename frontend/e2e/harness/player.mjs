// Singing in the player (player.html): open a song, then sing it through once with the page's microphone (the fake
// one each browser is launched with) and read the results.
import { expect } from "@playwright/test";

/** Open the song in the player on `page`, and wait for the player to show. */
export async function openPlayer(page, song) {
  await page.goto(`/player.html?id=${song}`);
  await expect(page.locator("#player")).toBeVisible();
}

/** Sing the song open in `page` through once; what the results panel and the live view showed. */
export async function sing(page) {
  await page.locator("#mic").click();
  await page.locator("#play").click();
  // the playhead advances and a lyric line lights up
  await expect.poll(async () => parseFloat(await page.locator("#roll").getAttribute("data-time")), { message: "playhead" }).toBeGreaterThan(1);
  await expect(page.locator(".lyric-line.active")).toBeVisible();
  let liveScore = 0, comboShown = false;
  const deadline = Date.now() + 60_000; // the song is 7 s: a missing results panel fails here, not at the test's timeout
  while (!(await page.locator("#results").isVisible())) {
    if (Date.now() > deadline) throw new Error("the results panel never showed after the song");
    liveScore = Math.max(liveScore, parseInt(await page.locator("#score").textContent(), 10) || 0);
    comboShown ||= /\bshow\b/.test((await page.locator("#combo-flash").getAttribute("class")) ?? "");
    await page.waitForTimeout(100);
  }
  // the save is answered after the panel shows: wait for its message rather than read it at once
  await expect(page.locator("#saved")).not.toHaveText("");
  return {
    liveScore, comboShown,
    final: parseInt(await page.locator("#final-score").textContent(), 10),
    tally: await page.locator("#judgement-tally").textContent(),
    combo: await page.locator("#combo-result").textContent(),
    saved: await page.locator("#saved").textContent(),
  };
}
