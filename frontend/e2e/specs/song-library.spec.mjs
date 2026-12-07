// The song library, which is the home page ("/"), on the real pipeline: the site opens on it, it lists the catalog and the
// music folder's files together (the stack's synthesised tracks, tests/e2e/music_stub.py), search and the filters narrow
// the list, a chosen folder file goes through processing with its status on its row until it can be sung, and axe finds
// nothing wrong with the page.
import AxeBuilder from "@axe-core/playwright";
import { test, expect } from "../harness/fixtures.mjs";

const NOTHING = /Nothing Online/; // "Lookups/E2E Lookup - Nothing Online.wav": nothing in its tags, no lyrics
const READY = /One Note Ready/; // "Ready/E2E Synth - One Note Ready.wav": a timed .lrc beside it

/** axe finds nothing wrong with the page as drawn. */
async function expectNoAxeProblems(page) {
  const found = await new AxeBuilder({ page }).analyze();
  expect(found.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`), "accessibility problems").toEqual([]);
}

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
  await page.getByRole("link", { name: "manage your music folders" }).click();
  await expect(page).toHaveURL(/\/music\.html$/);
  await rescanAll(page);

  // landing: the folder's files are listed, each said to be in your folders
  await page.goto("/");
  const rows = page.locator("#library-rows tr");
  await expect(page.locator("#library-table")).toBeVisible();
  await expect(rows.filter({ hasText: NOTHING })).toHaveCount(1);
  await expect(rows.filter({ hasText: READY })).toHaveCount(1);
  await expect(rows.filter({ hasText: NOTHING })).toContainText("In your folders");

  // search narrows both sources to what matches, and clearing it brings the rest back
  const everything = await rows.count();
  await page.getByRole("searchbox", { name: "Search" }).fill("Nothing Online");
  await expect(rows).toHaveCount(1);
  await expect(page.locator("#status")).toHaveText("1 song");
  await page.getByRole("searchbox", { name: "Search" }).fill("");
  await expect(rows).toHaveCount(everything);

  // filters: where a song is, and whether it has lyrics
  await page.getByLabel("Show").selectOption("folders");
  await expect(rows.filter({ hasNotText: /your folders/ })).toHaveCount(0);
  await page.getByLabel("Show").selectOption("all");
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

  // add it to the game: its row follows the song until it is ready to sing
  await page.locator("#process-selected").click();
  await expect(row.locator("td").nth(5)).toHaveText("Ready to sing", { timeout: 20 * 60_000 });
  await expect(row.locator("td").nth(2)).toHaveText("In the game and your folders");
  await expect(page.locator("#status")).toHaveText(/^1 (imported|already there)$/);
  const href = await row.getByRole("link", { name: "Ready to sing" }).getAttribute("href");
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
