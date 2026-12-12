// The song library, which is the home page ("/"), on the real pipeline: the site opens on it, it lists the catalog and the
// music folder's files in two views (Ready to sing, and Your music not yet processed, each with a count; the tracks are
// the stack's synthesised ones, tests/e2e/music_stub.py), search and the filters narrow the view, a chosen folder file
// joins the processing queue and moves to Ready to sing when it can be sung, and axe finds nothing wrong with the page.
import { expectNoAxeProblems } from "../harness/axe.mjs";
import { test, expect } from "../harness/fixtures.mjs";

const NOTHING = /Nothing Online/; // "Lookups/E2E Lookup - Nothing Online.wav": nothing in its tags, no lyrics
const READY = /One Note Ready/; // "Ready/E2E Synth - One Note Ready.wav": a timed .lrc beside it

/** On the music folders page: scan every folder and wait until the scan has finished. */
async function rescanAll(page) {
  await page.locator("#rescan-all").click();
  await expect(page.locator("#folder-status")).toHaveText(/^Scan finished: /, { timeout: 60_000 });
}

test("the site opens on the song library: search, filters, and adding a folder file to the game", async ({ open, seed }) => {
  test.setTimeout(25 * 60_000); // one song through separation on the CPU
  const host = await open("host");
  const { page } = host;
  await seed.host(host.context);

  // the host's music folders are managed from the library's own link; a scan fills the index
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Song library" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Library" })).toHaveAttribute("aria-current", "page");
  await page.getByRole("link", { name: "look up lyrics and import from your music" }).click();
  await expect(page).toHaveURL(/\/music\.html$/);
  await rescanAll(page);

  // landing: the page opens on the ready songs when there are some, else on the folder's files; go to the files
  await page.goto("/");
  const rows = page.locator("#library-rows tr");
  const poolTab = page.getByRole("tab", { name: /^Your music, not yet processed \(\d+\)$/ });
  const readyTab = page.getByRole("tab", { name: /^Ready to sing \(\d+\)$/ });
  await expect(page.locator("#library-table")).toBeVisible();
  await poolTab.click();
  await expect(poolTab).toHaveAttribute("aria-selected", "true");
  await expect(rows.filter({ hasText: NOTHING })).toHaveCount(1);
  await expect(rows.filter({ hasText: READY })).toHaveCount(1);
  await expect(rows.filter({ hasText: NOTHING }), "a file says whether lyrics were found").toContainText("No lyrics");
  await expect(rows.filter({ hasText: READY }).locator("td").nth(2)).toHaveText("Lyrics");

  // the tabs are reached with the arrow keys
  await poolTab.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(readyTab).toHaveAttribute("aria-selected", "true");
  await expect(readyTab).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(poolTab).toHaveAttribute("aria-selected", "true");

  // search narrows both sources to what matches, and clearing it brings the rest back
  const everything = await rows.count();
  await page.getByRole("searchbox", { name: "Search" }).fill("Nothing Online");
  await expect(rows).toHaveCount(1);
  await expect(page.locator("#status")).toHaveText("1 song");
  await page.getByRole("searchbox", { name: "Search" }).fill("");
  await expect(rows).toHaveCount(everything);

  // filters: whether it has lyrics, within the view
  await page.getByLabel("Has lyrics").check();
  await expect(rows.filter({ hasText: NOTHING })).toHaveCount(0);
  await expect(rows.filter({ hasText: READY })).toHaveCount(1);
  await page.getByLabel("Has lyrics").uncheck();

  // axe, with the list drawn
  await expectNoAxeProblems(page);

  // keyboard: a file is chosen with the space bar, and the button then says how many
  const row = rows.filter({ hasText: NOTHING });
  await row.getByRole("checkbox").focus();
  await page.keyboard.press("Space");
  await expect(page.locator("#process-selected")).toHaveText("Add 1 selected to the game");

  // add it to the game: it joins the processing queue, then moves to Ready to sing when it can be sung
  await page.locator("#process-selected").click();
  await expect(page.locator("#queue-list li", { hasText: NOTHING })).toHaveCount(1);
  await expect(rows.filter({ hasText: NOTHING }), "it left the pool").toHaveCount(0);
  await readyTab.click(); // the Ready view follows the queue: the song appears in it without a reload
  const sung = rows.filter({ hasText: NOTHING }).getByRole("link", { name: "Sing now" });
  await expect(sung).toBeVisible({ timeout: 20 * 60_000 });
  await expect(page.locator("#queue-list li", { hasText: NOTHING })).toHaveCount(0);

  // queued for the night from its row: it appears beside the list, and the host takes it out again
  const turn = page.locator("#tonight-list li", { hasText: NOTHING });
  await rows.filter({ hasText: NOTHING }).getByRole("button", { name: /^Add .* to the queue$/ }).click();
  await expect(turn).toHaveCount(1);
  await turn.getByRole("button", { name: /^Remove: / }).click();
  await expect(turn).toHaveCount(0);
  const href = await sung.getAttribute("href");
  await page.goto(`/${href}`);
  await expect(page.locator("#player")).toBeVisible();
});

test("a host finds lyrics online from the library page (the lookup is stubbed: no real LRCLIB calls)", async ({ open, seed }) => {
  const host = await open("host", { allow: [/^503 POST \/api\/v1\/music\/lookup/, /Failed to load resource.*503/] }); // the stubbed "switched off" answer
  const { page } = host;
  await seed.host(host.context);
  await page.goto("/music.html");
  await rescanAll(page);

  const asked = [];
  const answers = [
    { checked: 20, found: 3, remaining: 5 },
    { checked: 5, found: 1, failed: 1, remaining: 0 },
  ];
  await page.route("**/api/v1/music/lookup", (route) => {
    asked.push(route.request().postDataJSON());
    return route.fulfill({ json: answers[asked.length - 1] });
  });
  await page.goto("/");
  await expect(page.locator("#library-table")).toBeVisible();

  // keyboard: the button is reached with Tab order and pressed with Enter
  const find = page.getByRole("button", { name: "Find lyrics online" });
  await find.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#lookup-status")).toHaveText("Done. Checked 25, found 4, 1 failed.");
  expect(asked).toEqual([{ limit: 20 }, { limit: 20 }]);
  await expect(find).toBeEnabled();

  // online lookups switched off: a plain message
  await page.unroute("**/api/v1/music/lookup");
  await page.route("**/api/v1/music/lookup", (route) =>
    route.fulfill({ status: 503, json: { detail: "Online lookups are switched off (ENRICH_ONLINE=0)" } }),
  );
  await find.click();
  await expect(page.locator("#lookup-status")).toHaveText("Online lookups are switched off (ENRICH_ONLINE=0)");

  await expectNoAxeProblems(page);
});

test("a host names a Track 01 file from the library: the filter, the candidates from its folder, and Use this", async ({ open, seed }) => {
  const host = await open("host");
  const { page } = host;
  await seed.host(host.context);
  await page.goto("/music.html");
  await rescanAll(page);

  // "Unnamed/Track 01.wav" has a placeholder name; "mix.m3u" beside it names it (tests/e2e/music_stub.py)
  await page.goto("/");
  await page.getByRole("tab", { name: /^Your music, not yet processed \(\d+\)$/ }).click();
  await page.getByLabel("Name unknown").check();
  const rows = page.locator("#library-rows tr");
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText("Track 01");
  await rows.getByRole("button", { name: "Find the name of Track 01" }).click();
  await expect(rows).toContainText("E2E Unnamed - Picked Name (playlist)");

  // renaming is off until an administrator allows it, so renaming the file is explained, not offered
  await expect(rows).toContainText("Renaming files is off");
  await expect(rows.getByLabel("Also rename the file")).toHaveCount(0);
  await expectNoAxeProblems(page);

  // Use this keeps the name in the game: the file is no longer "Name unknown", and the library shows the chosen name
  await rows.getByRole("button", { name: /^Use E2E Unnamed - Picked Name/ }).click();
  await expect(page.locator("#status")).toContainText("Saved the name E2E Unnamed - Picked Name");
  await expect(rows).toHaveCount(0);
  await page.getByLabel("Name unknown").uncheck();
  await expect(rows.filter({ hasText: "E2E Unnamed - Picked Name" })).toHaveCount(1);
});
