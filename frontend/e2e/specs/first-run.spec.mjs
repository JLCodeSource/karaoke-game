// The first-run guide on the real stack: the library points a fresh install at it, it says how to make the first host
// (the stack's host exists already, so that one answer is stubbed), and with the host signed in it leads from "no folder
// chosen" to a song in the game: pick a folder inside the mounted music, follow its scan, choose the song in the library,
// and wait until it can be sung. The stack's folders are taken out first and put back after, so the other specs see
// what they expect. Keyboard-driven, and axe finds nothing wrong with the guide.
import { expectNoAxeProblems } from "../harness/axe.mjs";
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";

const READY = /One Note Ready/; // "Ready/E2E Synth - One Note Ready.wav": a timed .lrc beside it (tests/e2e/music_stub.py)

test("a stack with no host leads to creating the first host, with the command to run", async ({ open }) => {
  const { page } = await open("host", { allow: SIGNED_OUT });
  await page.route("**/api/v1/first-run", (route) => route.fulfill({ json: { host_exists: false, music_mounted: true, folders_chosen: false } }));
  await page.goto("/");
  await expect(page.locator("#first-run")).toBeVisible();
  await expect(page.locator("#first-run-text")).toContainText("first host");
  await page.getByRole("link", { name: "Get started" }).click();
  await expect(page).toHaveURL(/\/welcome\.html$/);
  await expect(page.locator("#step-host")).toHaveAttribute("aria-current", "step");
  await expect(page.locator("#host-new")).toContainText("host_cli grant");
  await expect(page.getByRole("link", { name: "Create an account" })).toBeVisible();
  await expectNoAxeProblems(page);
});

test("a host picks a folder, follows its scan, and adds a song from the library", async ({ open, seed }) => {
  test.setTimeout(25 * 60_000); // one song through separation on the CPU
  const host = await open("host");
  const { page } = host;
  await seed.host(host.context);
  await page.goto("/music.html");
  await expect(page.locator("#music-table")).toBeVisible();

  // a fresh install: no folder chosen yet (the stack's folders are put back at the end)
  const before = await page.evaluate(async () => (await (await fetch("/api/v1/music/folders")).json()).folders);
  const send = (method, path, body) =>
    page.evaluate(async ([m, p, b]) => (await fetch(p, { method: m, headers: { "Content-Type": "application/json" }, body: b ? JSON.stringify(b) : undefined })).status, [method, path, body]);
  let song = null; // the song the test adds: deleted at the end, with the folder it came from
  try {
    for (const folder of before) expect(await send("DELETE", `/api/v1/music/folders/${folder.folder_id}`)).toBe(204);

    // the library points at the guide, and the link leads there
    await page.goto("/");
    await expect(page.locator("#first-run")).toBeVisible();
    await expect(page.locator("#first-run-text")).toContainText("no folders are chosen");
    await page.getByRole("link", { name: "Get started" }).click();
    await expect(page).toHaveURL(/\/welcome\.html$/);
    await expect(page.locator("#step-music")).toHaveAttribute("aria-current", "step");
    await expect(page.locator("#step-host")).toHaveAttribute("data-state", "done");
    await expect(page.getByRole("button", { name: "Add Ready" })).toBeVisible();
    await expectNoAxeProblems(page);

    // keyboard: pick the folder with Enter; its scan is followed to the hand-over
    await page.getByRole("button", { name: "Add Ready" }).focus();
    await page.keyboard.press("Enter");
    await expect(page.locator("#songs-go")).toBeVisible({ timeout: 60_000 });
    await expect(page.locator("#songs-note")).toHaveText(/^Scan finished: /);
    await expect(page.locator("#step-songs")).toHaveAttribute("aria-current", "step");

    // the library no longer points at the guide, and lists the folder's song
    await page.getByRole("link", { name: "Open the library" }).click();
    await expect(page).toHaveURL(/\/$/);
    const rows = page.locator("#library-rows tr");
    await page.getByRole("tab", { name: /^Your music, not yet processed/ }).click(); // other songs may be ready already
    await expect(rows.filter({ hasText: READY })).toHaveCount(1);
    await expect(page.locator("#first-run")).toBeHidden();

    // choose the song with the space bar and add it to the game
    const row = rows.filter({ hasText: READY });
    await row.getByRole("checkbox").focus();
    await page.keyboard.press("Space");
    await page.locator("#process-selected").click();
    await page.getByRole("tab", { name: /^Ready to sing/ }).click(); // the song joins the queue, then appears here
    const sing = rows.filter({ hasText: READY }).getByRole("link", { name: "Ready to sing" });
    await expect(sing).toBeVisible({ timeout: 20 * 60_000 });
    song = new URL(await sing.getAttribute("href"), page.url()).searchParams.get("id");
  } finally {
    // the other specs expect the stack as it was: only its folders, and no song of ours (a folder added again would not
    // be linked to the song, so the library would list it twice)
    if (song) expect(await send("DELETE", `/api/v1/songs/${song}`)).toBe(204);
    const now = await page.evaluate(async () => (await (await fetch("/api/v1/music/folders")).json()).folders);
    for (const folder of now) await send("DELETE", `/api/v1/music/folders/${folder.folder_id}`);
    for (const folder of before) await send("POST", "/api/v1/music/folders", { path: folder.path, label: folder.label });
  }
});
