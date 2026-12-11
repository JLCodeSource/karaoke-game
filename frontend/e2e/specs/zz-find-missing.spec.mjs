// "Find what's missing" on the library page, against the stack's stubbed LRCLIB, MusicBrainz and Cover Art Archive
// (tests/e2e/music_stub.py): a host starts the job, it runs to its end on the server, and a device that is not signed in
// follows the same counts without any buttons. Named to run last: what it finds changes the shared stack's library.
import { expectNoAxeProblems } from "../harness/axe.mjs";
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";

const FINISHED = /^(Done: \d+ found, \d+ not found, 0 failed\.|Nothing is missing\.)$/;

test("find what's missing: a host starts it and every device follows it", async ({ open, seed }) => {
  test.setTimeout(10 * 60_000);
  const host = await open("host");
  const { page } = host;
  await seed.host(host.context);

  await page.goto("/music.html"); // the folder's files must be in the index
  await page.locator("#rescan-all").click();
  await expect(page.locator("#folder-status")).toHaveText(/^Scan finished: /, { timeout: 60_000 });

  await page.goto("/");
  await page.getByRole("button", { name: "Find what's missing" }).click();
  const progress = page.locator("#missing-status");
  await expect(progress).toHaveText(FINISHED, { timeout: 5 * 60_000 }); // one lookup a second at most
  await expect(page.getByRole("button", { name: "Find what's missing" })).toBeVisible();
  await expectNoAxeProblems(page);
  const said = await progress.textContent();

  const guest = await open("phone", { allow: SIGNED_OUT }); // nobody signed in
  await guest.page.goto("/");
  await expect(guest.page.locator("#missing-status")).toHaveText(said);
  await expect(guest.page.getByRole("button", { name: "Find what's missing" })).toBeHidden();
});
