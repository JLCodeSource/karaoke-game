// A duet on the TV, on the real stack: one turn for two singers, each with a phone. Both are heard, each scores on their
// own, and one leaving does not take the other with them.
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";
import { held, oneNote } from "../harness/wav.mjs";
import { clearQueue, queueSong } from "../harness/queue.mjs";
import { joinPath } from "../harness/phone.mjs";

const ROOMS = "/api/v1/phone/rooms";
const TITLE = "Duet One Note";
const SONG = oneNote(30), IN_TUNE = held();

test("a duet: two phones sing one turn on the TV, each with a score", async ({ open, seed }) => {
  test.setTimeout(30 * 60_000); // the song through separation on the first run
  await seed.song(TITLE, SONG);
  const remote = await open("remote");
  await seed.host(remote.context);
  await clearQueue(remote.context.request);
  const tv = await open("tv", { allow: SIGNED_OUT });
  await tv.page.addInitScript(() => { navigator.getAutoplayPolicy = () => "allowed"; });
  const roomsOpened = [];
  tv.page.on("response", (r) => r.request().method() === "POST" && r.url().endsWith(ROOMS) && roomsOpened.push(r));
  await tv.page.goto("/tv.html?results=4");
  await expect(tv.page.locator("#tv-remote-link")).toHaveText(/\/remote\.html$/);
  await remote.page.goto(new URL(await tv.page.locator("#tv-remote-link").textContent()).pathname);
  await queueSong(remote.page, TITLE, "Ann & Bob");
  await remote.page.locator("#remote-next").click();
  if (await tv.page.locator("#tv-start-box").isVisible()) await tv.page.locator("#tv-start").click();
  await expect.poll(() => roomsOpened.length, { message: "the TV opens the night's phone room" }).toBe(1);
  const { join_url: joinUrl } = await roomsOpened[0].json();

  const song = tv.page;
  const phones = [];
  for (let i = 0; i < 2; i++) {
    const phone = await open("phone", { allow: SIGNED_OUT, mic: IN_TUNE });
    await phone.page.goto(joinPath(joinUrl));
    await phone.page.locator("#start-mic").tap();
    await expect(phone.page.locator("#status")).toHaveText(/^Connected/);
    phones.push(phone);
  }
  await expect.poll(async () => Number(await tv.page.locator("#tv-score").textContent()), { message: "the first singer's score", timeout: 20_000 }).toBeGreaterThan(5);
  await expect(song.locator("#second-score"), "the second singer's score").toHaveText(/^\D+ [1-9]\d*$/, { timeout: 20_000 });

  // the TV makes a code for a named singer: the room's join link with their name to fill in, and its QR code
  await expect(tv.page.locator("#tv-code-singer option")).toHaveText(["Ann", "Bob"]);
  await tv.page.keyboard.press("Tab"); // a key at the TV opens the host panel
  await tv.page.locator("#tv-code-singer").selectOption("Bob");
  await tv.page.locator("#tv-code-show").click();
  await expect(tv.page.locator("#tv-code-qr svg")).toBeVisible();
  await expect(tv.page.locator("#tv-code-link")).toHaveAttribute("href", /#.*\bsinger=Bob\b/);

  await phones[1].page.locator("#stop").tap();
  await expect(song.locator("#second-score"), "the second singer has gone").toBeHidden({ timeout: 15_000 });
  await expect(song.locator("#phone-status"), "the first singer's phone is still there").toHaveText("Phone connected.");
  await clearQueue(remote.context.request);

  // the remote leaves, and the TV says so: the next test finds a stack with no remote connected
  await remote.page.close();
  await expect(tv.page.locator("#tv-join-status")).toHaveText(/remote disconnected/i, { timeout: 60_000 });
});
