// A whole karaoke night on the real stack: the TV, the host's remote and three phones. Ann is a guest; Bob and Cat are
// signed in. Each queues a song from their own phone; the host reorders; a guest may only change their own turn. The TV
// plays the turns in order, each singer's phone joins the night's one phone room and sings into it with the fake
// microphone; scores show, the night's ranking shows between songs; a phone drops and comes back; the host skips a turn;
// the night ends with the ranking on the idle TV.
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";

const ROOMS = "/api/v1/phone/rooms";

/** Queue `title` from a phone's remote page, sung by `singer`. */
async function queue(page, title, singer) {
  await page.locator("#remote-singers").fill(singer);
  await page.locator(`#remote-results li:has-text("${title}") button:has-text("Add")`).click();
  await expect(page.locator("#remote-notice")).toContainText(title);
}

const upNext = (tv) => tv.locator("#tv-upnext li");

/** Join the TV's phone room from `phone` with the join link, start its microphone; wait until both ends say so. */
async function joinAndSing(phone, tv, joinUrl) {
  const link = new URL(joinUrl);
  await phone.goto(`${link.pathname}${link.hash}`);
  await phone.locator("#start-mic").tap();
  await expect(phone.locator("#status")).toHaveText(/^Connected/);
  await expect(tv.frameLocator("#tv-frame").locator("#phone-status")).toHaveText("Phone connected.");
}

test("a karaoke night: the TV, the host's remote and three phones", async ({ open, seed }) => {
  test.setTimeout(30 * 60_000); // three songs through separation on the first run
  const titles = ["Night Tune One", "Night Tune Two", "Night Tune Three"];
  for (const title of titles) await seed.song(title);

  // --- the TV: idle, showing where the remote is
  const tv = await open("tv", { allow: SIGNED_OUT });
  const roomsOpened = [];
  tv.page.on("response", (r) => r.request().method() === "POST" && r.url().endsWith(ROOMS) && roomsOpened.push(r));
  await tv.page.goto("/tv.html?results=4");
  await expect(tv.page.locator("#tv-remote-link")).toHaveText(/\/remote\.html$/);
  await expect(tv.page.locator("#tv-qr svg")).toBeVisible();
  const remotePath = new URL(await tv.page.locator("#tv-remote-link").textContent()).pathname;
  if (await tv.page.locator("#tv-start-box").isVisible()) await tv.page.locator("#tv-start").click();
  await expect(tv.page.locator("#tv-idle")).toBeVisible();

  // --- the host's remote (scanned from the TV's code), and three phones on the remote page
  const remote = await open("remote");
  await seed.host(remote.context);
  await remote.page.goto(remotePath);
  await expect(remote.page.locator("#remote-next")).toBeDisabled();
  const ann = await open("phone", { allow: SIGNED_OUT });
  const bob = await open("phone"), cat = await open("phone");
  const bobAccount = await seed.account(bob.context, "Bob"), catAccount = await seed.account(cat.context, "Cat");
  for (const phone of [ann, bob, cat]) await phone.page.goto(remotePath);

  await queue(ann.page, titles[0], "Ann");
  await queue(bob.page, titles[1], bobAccount.name);
  await queue(cat.page, titles[2], catAccount.name);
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
  await expect.poll(() => roomsOpened.length, { message: "the TV opens the night's phone room" }).toBe(1);
  const { join_url: joinUrl } = await roomsOpened[0].json();
  await joinAndSing(ann.page, tv.page, joinUrl);
  await expect.poll(async () => Number(await tv.page.locator("#tv-score").textContent()), { message: "Ann's live score", timeout: 15_000 }).toBeGreaterThan(20);
  await expect(tv.page.locator("#tv-score-label")).toHaveText("Final score", { timeout: 30_000 });
  await expect(tv.page.locator("#tv-idle")).toBeVisible({ timeout: 15_000 });

  // --- between songs: the night's ranking, Ann under her guest name
  await expect(tv.page.locator("#tv-boards")).toBeVisible({ timeout: 15_000 });
  await expect(tv.page.locator("#tv-night li .who")).toHaveText(["Ann"]);

  // --- Cat's turn: the TV lets Ann's phone go, Cat's phone joins the same room; it drops and comes back
  await remote.page.locator("#remote-next").click();
  await expect(tv.page.locator("#tv-who")).toHaveText(catAccount.name);
  await expect(ann.page.locator("#status")).toHaveText(/next singer/, { timeout: 15_000 });
  await joinAndSing(cat.page, tv.page, joinUrl);
  await cat.page.reload(); // the phone drops (a reload, a screen lock): its resume secret takes it back in
  await expect(cat.page.locator("#status")).toHaveText(/^Connected/, { timeout: 15_000 });
  await expect(tv.page.frameLocator("#tv-frame").locator("#phone-status")).toHaveText("Phone connected.");

  // --- the host skips Cat (two taps): Bob's turn, Bob's phone joins and sings to the end
  await remote.page.locator("#remote-next").click();
  await expect(remote.page.locator("#remote-next")).toHaveText("Tap again to skip");
  await remote.page.locator("#remote-next").click();
  await expect(tv.page.locator("#tv-who")).toHaveText(bobAccount.name);
  await joinAndSing(bob.page, tv.page, joinUrl);
  await expect(tv.page.locator("#tv-score-label")).toHaveText("Final score", { timeout: 30_000 });
  expect(roomsOpened, "one phone room for the whole night").toHaveLength(1);

  // --- the night ends: the queue is empty, the idle TV shows the night's ranking
  await expect(tv.page.locator("#tv-idle")).toBeVisible({ timeout: 15_000 });
  await expect(remote.page.locator("#remote-next")).toBeDisabled();
  await expect(tv.page.locator("#tv-boards")).toBeVisible({ timeout: 15_000 });
  await expect(tv.page.locator("#tv-night li .who")).toContainText(["Ann", bobAccount.name].sort());
});
