// The singer's video box on the TV is a panel: drag it, resize it from its corner, move it with the arrow keys; it
// stays inside the screen's margins, is still there after a reload, and Reset position puts it back.
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";

test("the video box moves, resizes, stays inside the screen, is kept, and resets", async ({ open }) => {
  const tv = await open("tv-hd", { allow: SIGNED_OUT });
  await tv.page.goto("/tv.html?video=box");
  const box = tv.page.locator("#tv-video-box");
  // no camera is needed to try the panel: show the box, laid out as a box (as a stream does), and keep the idle screen
  // (which the page redraws whenever the queue changes, and which a singer's video is never shown with) from covering it
  const show = async () => {
    await expect(box, "the panel's handlers are on (its script loads after the page does)").toHaveAttribute("data-panels-ready", "true");
    await tv.page.addStyleTag({ content: "#tv-idle { display: none !important; }" });
    await tv.page.evaluate(() => { document.getElementById("tv-video-box").hidden = false; document.getElementById("tv-root").dataset.video = "box"; });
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
  await show();
  expect(Math.abs((await rect()).x - edge.x), "the place is kept").toBeLessThan(2);

  await tv.page.locator("#tv-video-reset").click();
  expect(Math.abs((await rect()).x - start.x), "reset puts it back").toBeLessThan(2);
});
