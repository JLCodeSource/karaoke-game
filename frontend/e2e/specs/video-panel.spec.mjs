// The singer's video box on the TV is a panel: drag it, resize it from its corner, move it with the arrow keys; it
// stays inside the screen's margins, is still there after a reload, and Reset position puts it back. A turn is playing
// and a video stream arrives through the page's own video sink, as a phone's camera does.
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";
import { oneNote } from "../harness/wav.mjs";
import { clearQueue, queueSong } from "../harness/queue.mjs";

const TITLE = "Panel One Note";

test("the video box moves, resizes, stays inside the screen, is kept, and resets", async ({ open, seed }) => {
  test.setTimeout(30 * 60_000); // the song through separation on the first run
  await seed.song(TITLE, oneNote(90));
  const remote = await open("remote");
  await seed.host(remote.context);
  await clearQueue(remote.context.request);
  const tv = await open("tv-hd", { allow: SIGNED_OUT });
  await tv.page.addInitScript(() => { navigator.getAutoplayPolicy = () => "allowed"; });
  await tv.page.goto("/tv.html?video=box&fakemic=1&results=3");
  await expect(tv.page.locator("#tv-remote-link")).toHaveText(/\/remote\.html$/);
  await remote.page.goto(new URL(await tv.page.locator("#tv-remote-link").textContent()).pathname);
  await queueSong(remote.page, TITLE, "Ann");
  await remote.page.locator("#remote-next").click();
  if (await tv.page.locator("#tv-start-box").isVisible()) await tv.page.locator("#tv-start").click();
  const box = tv.page.locator("#tv-video-box");
  /** The singer's camera arrives (a stream with a picture, from the page's own sink) while their turn plays. */
  const show = async () => {
    await expect(tv.page.locator("#tv-who")).toHaveText("Ann");
    await expect(tv.page.locator("#roll")).toBeVisible();
    await tv.page.evaluate(() => {
      const canvas = Object.assign(document.createElement("canvas"), { width: 320, height: 240 });
      canvas.getContext("2d").fillRect(0, 0, 320, 240);
      window.karaokeTvVideo.show(canvas.captureStream());
    });
  };
  await show();
  await expect(box).toBeVisible();
  const rect = async () => (await box.boundingBox());
  const start = await rect();

  await tv.page.mouse.move(start.x + start.width / 2, start.y + start.height / 2);
  await tv.page.mouse.down();
  await tv.page.mouse.move(start.x + start.width / 2 + 300, start.y + start.height / 2 + 150, { steps: 5 });
  await tv.page.mouse.up();
  const moved = await rect();
  expect(moved.x).toBeGreaterThan(start.x + 200);
  expect(moved.y).toBeGreaterThan(start.y + 100);

  const grip = await tv.page.locator("#tv-video-grip").boundingBox();
  await tv.page.mouse.move(grip.x + grip.width / 2, grip.y + grip.height / 2);
  await tv.page.mouse.down();
  await tv.page.mouse.move(grip.x + grip.width / 2 + 200, grip.y + grip.height / 2, { steps: 5 });
  await tv.page.mouse.up();
  expect((await rect()).width).toBeGreaterThan(moved.width + 100);

  const main = await tv.page.locator("#tv-main").boundingBox();
  await box.focus();
  for (let i = 0; i < 60; i++) await tv.page.keyboard.press("ArrowRight"); // far past the edge
  const edge = await rect();
  expect(edge.x + edge.width, "the right edge keeps its margin").toBeLessThanOrEqual(main.x + main.width * 0.98 + 1);

  await tv.page.reload();
  if (await tv.page.locator("#tv-start-box").isVisible()) await tv.page.locator("#tv-start").click();
  await show();
  expect(Math.abs((await rect()).x - edge.x), "the place is kept").toBeLessThan(2);

  await tv.page.keyboard.press("Tab"); // a key at the TV opens the host panel
  await tv.page.locator("#tv-video-reset").click();
  expect(Math.abs((await rect()).x - start.x), "reset puts it back").toBeLessThan(2);
  await clearQueue(remote.context.request);
  await remote.page.close();
  await expect(tv.page.locator("#tv-join-status")).toHaveText(/remote disconnected/i, { timeout: 60_000 });
});
