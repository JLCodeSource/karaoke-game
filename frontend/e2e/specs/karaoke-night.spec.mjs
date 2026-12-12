// A whole karaoke night on the real stack: the TV, the host's remote and three phones. Ann is a guest; Bob and Cat are
// signed in. Each queues a song from their own phone; the host reorders; a guest may only change their own turn. The TV
// plays the turns in order, each singer's phone joins the night's one phone room and sings into it with the fake
// microphone; scores show, the night's ranking shows between songs; a phone drops and comes back; the host skips a turn;
// the night ends with the ranking on the idle TV.
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";
import { held, oneNote } from "../harness/wav.mjs";
import { clearQueue, queueSong } from "../harness/queue.mjs";
import { joinPhone } from "../harness/phone.mjs";

const ROOMS = "/api/v1/phone/rooms";
// One-note songs, and phones whose microphone holds that note: a phone that joins at any moment is in tune. Cat's is 16 s,
// so her phone can drop, rejoin and be skipped before it ends.
const ONE_NOTE = oneNote(), ONE_NOTE_LONG = oneNote(24), IN_TUNE = held();

const upNext = (tv) => tv.locator("#tv-upnext li");

test("a karaoke night: the TV, the host's remote and three phones", async ({ open, seed }) => {
  test.setTimeout(30 * 60_000); // three songs through separation on the first run
  const titles = ["Night One Note A", "Night One Note B", "Night One Note Long"];
  for (const [i, title] of titles.entries()) await seed.song(title, i === 2 ? ONE_NOTE_LONG : ONE_NOTE);

  // --- the TV: idle, showing where the remote is
  const tv = await open("tv", { allow: SIGNED_OUT });
  const roomsOpened = [];
  tv.page.on("response", (r) => r.request().method() === "POST" && r.url().endsWith(ROOMS) && roomsOpened.push(r));
  await tv.page.goto("/tv.html?results=4&handover=3");
  // every time the heading names someone new, note whether the last song's stage was still showing
  await tv.page.evaluate(() => {
    window.singerChanges = [];
    let last = "";
    new MutationObserver(() => {
      const who = document.getElementById("tv-who").textContent;
      if (who && who !== last) window.singerChanges.push([who, document.getElementById("tv-stage").hidden]);
      last = who;
    }).observe(document.getElementById("tv-who"), { childList: true });
  });
  await expect(tv.page.locator("#tv-remote-link")).toHaveText(/\/remote\.html$/);
  await expect(tv.page.locator("#tv-qr svg")).toBeVisible();
  const remotePath = new URL(await tv.page.locator("#tv-remote-link").textContent()).pathname;
  if (await tv.page.locator("#tv-start-box").isVisible()) await tv.page.locator("#tv-start").click();

  // --- the host's remote (scanned from the TV's code), and three phones on the remote page
  const remote = await open("remote");
  await seed.host(remote.context);
  await clearQueue(remote.context.request);
  await expect(tv.page.locator("#tv-idle"), "nobody is singing yet").toBeVisible();
  await remote.page.goto(remotePath);
  await expect(remote.page.locator("#remote-next")).toBeDisabled();
  const ann = await open("phone", { allow: SIGNED_OUT, mic: IN_TUNE });
  const bob = await open("phone", { mic: IN_TUNE }), cat = await open("phone", { mic: IN_TUNE });
  const bobAccount = await seed.account(bob.context, "Bob"), catAccount = await seed.account(cat.context, "Cat");
  for (const phone of [ann, bob, cat]) await phone.page.goto(remotePath);

  await queueSong(ann.page, titles[0], "Ann");
  await queueSong(bob.page, titles[1], bobAccount.name);
  await queueSong(cat.page, titles[2], catAccount.name);
  await expect(upNext(tv.page)).toHaveText([/^Ann/, new RegExp(`^${bobAccount.name}`), new RegExp(`^${catAccount.name}`)]);

  // --- queue rules: a guest changes only their own turn; the host changes anyone's
  const annQueue = ann.page.locator("#remote-queue");
  await expect(annQueue.locator(`li:has-text("${bobAccount.name}") button[aria-label^="Remove"]`)).toHaveCount(0);
  await expect(annQueue.locator('li:has-text("Ann") button[aria-label^="Remove"]')).toHaveCount(1);
  const turns = (await (await ann.context.request.get("/api/v1/queue")).json()).turns;
  const bobTurn = turns.find((t) => t.singers.includes(bobAccount.name));
  expect((await ann.context.request.delete(`/api/v1/queue/${bobTurn.entry_id}`)).status(), "a guest removing another's turn").toBe(403);
  await remote.page.locator(`#remote-queue li:has-text("${catAccount.name}") button[aria-label^="Earlier"]`).click();
  await expect(upNext(tv.page)).toHaveText([/^Ann/, new RegExp(`^${catAccount.name}`), new RegExp(`^${bobAccount.name}`)]);

  // --- Ann's turn: the remote starts the night, Ann's phone joins the TV's room and sings; the TV scores her
  await remote.page.locator("#remote-next").click();
  if (await tv.page.locator("#tv-start-box").isVisible()) await tv.page.locator("#tv-start").click();
  await expect(tv.page.locator("#tv-who")).toHaveText("Ann");
  await expect(tv.page.locator("#tv-no-host"), "no host is signed in on this TV, and it says what that means").toContainText("No host is signed in on this TV");
  await expect.poll(() => roomsOpened.length, { message: "the TV opens the night's phone room" }).toBe(1);
  const { join_url: joinUrl } = await roomsOpened[0].json();
  await joinPhone(ann.page, tv.page, joinUrl);
  await expect.poll(async () => Number(await tv.page.locator("#tv-score").textContent()), { message: "Ann's live score", timeout: 15_000 }).toBeGreaterThan(20);
  await expect(tv.page.locator("#tv-score-label")).toHaveText("Final score", { timeout: 30_000 });

  // --- between songs: the night's ranking, Ann under her guest name
  await expect(tv.page.locator("#tv-boards")).toBeVisible({ timeout: 15_000 });
  await expect(tv.page.locator("#tv-night li .who")).toHaveText(["Ann"]);

  // --- Cat's turn: after the results the TV moves on by itself, lets Ann's phone go, and Cat's phone joins the same
  // room; it drops and comes back
  await expect(tv.page.locator("#tv-handover-who"), "the hand-over names Cat before her song").toHaveText(catAccount.name, { timeout: 15_000 });
  await expect(tv.page.locator("#tv-stage")).toBeHidden();
  await expect(tv.page.locator("#tv-who")).toHaveText(catAccount.name);
  await expect(ann.page.locator("#status")).toHaveText(/next singer/, { timeout: 15_000 });
  await joinPhone(cat.page, tv.page, joinUrl);
  await cat.page.reload(); // the phone drops (a reload): one tap, and its resume secret takes it back in
  await cat.page.locator("#start-mic").tap();
  await expect(cat.page.locator("#status")).toHaveText(/^Connected/, { timeout: 15_000 });
  await expect(tv.page.locator("#phone-status")).toHaveText("Phone connected.");

  // --- the host skips Cat (two taps): Bob's turn, Bob's phone joins and sings to the end
  await remote.page.locator("#remote-next").click();
  await expect(remote.page.locator("#remote-next")).toHaveText("Tap again to skip");
  await remote.page.locator("#remote-next").click();
  await expect(tv.page.locator("#tv-who")).toHaveText(bobAccount.name);
  await expect(remote.page.locator("#remote-who"), "the remote says who is singing").toHaveText(bobAccount.name);
  await joinPhone(bob.page, tv.page, joinUrl);
  await expect(tv.page.locator("#tv-score-label")).toHaveText("Final score", { timeout: 30_000 });
  expect(roomsOpened, "one phone room for the whole night").toHaveLength(1);
  const changes = await tv.page.evaluate(() => window.singerChanges);
  expect(changes.map(([who]) => who), "the turns, as the heading named them").toEqual(["Ann", catAccount.name, bobAccount.name]);
  expect(changes.filter(([, stageHidden]) => !stageHidden), "a song showing under the next singer's name").toEqual([]);

  // --- the night ends: the queue is empty, the idle TV shows the night's ranking
  await expect(tv.page.locator("#tv-idle")).toBeVisible({ timeout: 15_000 });
  await expect(remote.page.locator("#remote-next")).toBeDisabled();
  await expect(tv.page.locator("#tv-boards")).toBeVisible({ timeout: 15_000 });
  // ranked by score, so compare the names, not their order; Cat was skipped before her song ended
  await expect.poll(async () => (await tv.page.locator("#tv-night li .who").allTextContents()).sort(), { message: "the night's ranking", timeout: 15_000 })
    .toEqual(["Ann", bobAccount.name].sort());
  await expect(tv.page.locator("#tv-song-board-box"), "no song's board on the idle screen").toBeHidden();
  // a TV with no host signed in saves each turn as guests': Bob is on the night's board by name, not on his account
  expect((await (await bob.context.request.get("/api/v1/me/performances")).json()).performances).toEqual([]);
});
