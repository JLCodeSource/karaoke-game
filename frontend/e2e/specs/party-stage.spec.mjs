// The party screen plays a turn in its own page (no frame): the song fills the stage without spilling out of it, the
// pretend singer scores, and the next turn starts a fresh player (one set of controls, the new singer's name).
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";
import { oneNote } from "../harness/wav.mjs";
import { clearQueue, queueSong } from "../harness/queue.mjs";

const TITLES = ["Stage One Note A", "Stage One Note B"];

test("a party turn plays in the stage, scores, and the next singer gets a fresh player", async ({ open, seed }, testInfo) => {
  test.setTimeout(30 * 60_000); // the songs through separation on the first run
  for (const title of TITLES) await seed.song(title, oneNote(12));
  const remote = await open("remote");
  await seed.host(remote.context);
  await clearQueue(remote.context.request);
  const tv = await open("tv-hd", { allow: SIGNED_OUT });
  await tv.page.addInitScript(() => { navigator.getAutoplayPolicy = () => "allowed"; });
  await tv.page.goto("/tv.html?results=3&fakemic=1");
  await expect(tv.page).toHaveURL(/\/player\.html\?mode=party/);
  await expect(tv.page.locator("#tv-remote-link")).toHaveText(/\/remote\.html$/);
  await remote.page.goto(new URL(await tv.page.locator("#tv-remote-link").textContent()).pathname);
  await queueSong(remote.page, TITLES[0], "Ann");
  await queueSong(remote.page, TITLES[1], "Bea");
  await remote.page.locator("#remote-next").click();
  if (await tv.page.locator("#tv-start-box").isVisible()) await tv.page.locator("#tv-start").click();

  // --- Ann's turn: the song is in the stage, inside it, with the sidebar beside it, and the pretend singer scores
  await expect(tv.page.locator("#tv-who")).toHaveText("Ann");
  const stage = tv.page.locator("#tv-stage");
  await expect(stage.locator("#roll")).toBeVisible();
  await expect(tv.page.locator("#play"), "the player's controls are hidden on the TV").toBeHidden();
  await expect(tv.page.locator("#tv-frame"), "no frame").toHaveCount(0);
  await expect.poll(async () => Number(await tv.page.locator("#tv-score").textContent()), { timeout: 20_000 }).toBeGreaterThan(5);
  const inside = async (selector) => {
    const [outer, inner] = [await stage.boundingBox(), await tv.page.locator(selector).boundingBox()];
    return outer && inner && inner.x >= outer.x - 1 && inner.y >= outer.y - 1 && inner.x + inner.width <= outer.x + outer.width + 1 && inner.y + inner.height <= outer.y + outer.height + 1;
  };
  expect(await inside("#roll"), "the notes fit the stage").toBe(true);
  expect(await inside("#lyrics"), "the lyrics fit the stage").toBe(true);
  await testInfo.attach("party-stage", { body: await tv.page.screenshot(), contentType: "image/png" });
  await tv.page.screenshot({ path: testInfo.outputPath("party-stage.png") });
  await expect(tv.page.locator("#tv-score-label")).toHaveText("Final score", { timeout: 30_000 });

  // --- Bea's turn: the TV moves on by itself, with a new player (not a second one on top of the first)
  await expect(tv.page.locator("#tv-who")).toHaveText("Bea", { timeout: 20_000 });
  await expect(tv.page.locator("#roll")).toHaveCount(1);
  await expect.poll(async () => Number(await tv.page.locator("#tv-score").textContent()), { timeout: 20_000 }).toBeGreaterThan(5);
  await expect(tv.page.locator("#tv-score-label")).toHaveText("Final score", { timeout: 30_000 });
  await clearQueue(remote.context.request);
  await remote.page.close();
  await expect(tv.page.locator("#tv-join-status")).toHaveText(/remote disconnected/i, { timeout: 60_000 });
});
