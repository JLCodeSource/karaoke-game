// Joining a turn that is already playing, on the real stack: a second phone taps "Join as duet" or "Join to compete" and
// becomes the turn's second voice, scored beside the first; the TV says how they joined, and the results end in one line
// about the two.
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";
import { held, oneNote } from "../harness/wav.mjs";
import { clearQueue, queueSong } from "../harness/queue.mjs";
import { joinPath } from "../harness/phone.mjs";

const ROOMS = "/api/v1/phone/rooms";
const SONG = oneNote(30), IN_TUNE = held();

for (const [button, note, result] of [
  ["#join-duet", /^.+ \d+ \(duet\)$/, /a duet: \d+/],
  ["#join-compete", /^.+ \d+ \(competing\)$/, /(beats|tie)/],
]) {
  test(`a second phone joins a playing turn with ${button}`, async ({ open, seed }) => {
    test.setTimeout(30 * 60_000); // the song through separation on the first run
    const title = `Join One Note ${button.slice(6)}`;
    await seed.song(title, SONG);
    const remote = await open("remote");
    await seed.host(remote.context);
    await clearQueue(remote.context.request);
    const tv = await open("tv", { allow: SIGNED_OUT });
    await tv.page.addInitScript(() => { navigator.getAutoplayPolicy = () => "allowed"; });
    const roomsOpened = [];
    tv.page.on("response", (r) => r.request().method() === "POST" && r.url().endsWith(ROOMS) && roomsOpened.push(r));
    await tv.page.goto("/tv.html?results=8");
    await expect(tv.page.locator("#tv-remote-link")).toHaveText(/\/remote\.html$/);
    await remote.page.goto(new URL(await tv.page.locator("#tv-remote-link").textContent()).pathname);
    await queueSong(remote.page, title, "Ann");
    await remote.page.locator("#remote-next").click();
    if (await tv.page.locator("#tv-start-box").isVisible()) await tv.page.locator("#tv-start").click();
    await expect.poll(() => roomsOpened.length, { message: "the TV opens the night's phone room" }).toBe(1);
    const { join_url: joinUrl } = await roomsOpened[0].json();

    const phones = [];
    for (let i = 0; i < 2; i++) {
      const phone = await open("phone", { allow: SIGNED_OUT, mic: IN_TUNE });
      await phone.page.goto(joinPath(joinUrl));
      await phone.page.locator("#start-mic").tap();
      await expect(phone.page.locator("#status")).toHaveText(/^Connected/);
      phones.push(phone);
    }
    await expect(tv.page.locator("#second-score"), "a phone that has not joined the turn is not scored").toBeHidden();
    await phones[1].page.locator(button).tap();
    await expect(tv.page.locator("#second-score"), "the TV says how they joined").toHaveText(note, { timeout: 20_000 });
    await expect(tv.page.locator("#second-result"), "the results end in one line about both").toHaveText(result, { timeout: 60_000 });

    await clearQueue(remote.context.request);
    await remote.page.close();
    await expect(tv.page.locator("#tv-join-status")).toHaveText(/remote disconnected/i, { timeout: 60_000 });
  });
}
