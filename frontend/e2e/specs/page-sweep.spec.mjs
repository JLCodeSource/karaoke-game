// Every page that no workflow test drives yet loads its modules and renders on the real stack, under the app's page
// policy, with what it shows seeded through the API: the add-a-song form, your music, the melody editor, the account,
// your recordings, a share link's viewer, and a phone before it joins.
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";
import { oneNote } from "../harness/wav.mjs";

const TITLE = "Night One Note A"; // the night's first song: the same upload, whichever test seeds it first

test("the add, music and melody pages render", async ({ open, seed }) => {
  const song = await seed.song(TITLE, oneNote());
  const { page, context } = await open("host", { allow: SIGNED_OUT });
  await page.goto("/add.html");
  await expect(page.locator("#song-form #audio")).toBeVisible();

  await seed.host(context); // the music folder is the host's to import from
  await page.goto("/music.html");
  await expect(page.locator("#music-table")).toBeVisible(); // the stack's folder is set, and empty
  await expect(page.locator("#status")).toHaveText(/^\d+ files?$/);

  await page.goto(`/melody.html?id=${song}`);
  await expect(page.locator("#title")).toHaveText(`${TITLE} - E2E Synth`);
});

test("a player's account and recordings pages, and a share link's viewer", async ({ open, seed }) => {
  const song = await seed.song(TITLE, oneNote());
  const { page, context } = await open("host");
  const account = await seed.account(context, "Sweep");
  await page.goto("/account.html");
  await expect(page.locator("body")).toContainText(account.name);

  // a video take, uploaded as the TV does, then shared
  const origin = new URL(page.url()).origin;
  const upload = await context.request.post(`/api/v1/recordings?song_id=${song}&kind=video&offset_ms=0`, {
    headers: { "Content-Type": "video/webm", Origin: origin }, data: Buffer.from("not really a video"),
  });
  expect(upload.status(), await upload.text()).toBe(201);
  const { recording_id: id } = await upload.json();
  await page.goto("/recordings.html");
  await expect(page.locator("#recording-list li video")).toHaveCount(1);
  // named by the song's id, not its title, as the page is today (bead karaoke-recordings-row-title)
  await expect(page.locator("#recording-list li")).toContainText(`Video of ${song}`);

  const share = await context.request.post(`/api/v1/recordings/${id}/shares`, { headers: { Origin: origin }, data: { expires_in_days: 1 } });
  expect(share.status(), await share.text()).toBe(201);
  const { token } = await share.json();
  const viewer = await open("phone", { allow: SIGNED_OUT });
  await viewer.page.goto(`/watch.html#${token}`);
  await expect(viewer.page.locator("#player video")).toHaveCount(1);
  await expect(viewer.page.locator("#player > *"), "the viewer shows the one recording and nothing else").toHaveCount(1);
});

test("a phone opened from a join link waits for its tap", async ({ open }) => {
  const { page } = await open("phone", { allow: SIGNED_OUT });
  await page.goto("/phone.html#room=r&token=t");
  await expect(page.locator("#start-box")).toBeVisible();
});
