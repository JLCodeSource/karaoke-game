// "Your music" (music.html) on the real pipeline: the host lists the music folder (synthesised tracks that the e2e stack
// writes, tests/e2e/music_stub.py), looks up what two of them lack (the lookups answered by that stub, never the
// internet), imports the chosen songs and sees them go through processing in the catalog, and a player in another
// browser sings one. Then the paths the folder refuses, and what the page shows for an empty folder.
import { test, expect } from "../harness/fixtures.mjs";
import { held } from "../harness/wav.mjs";

// The stub's folder: what each file already has, and what its lookups answer
const READY = "Ready/E2E Synth - One Note Ready.wav"; // a timed .lrc beside it and a cover.png in its folder
const FOUND = "Lookups/E2E Lookup - Found Online.wav"; // nothing: the lookups find timed lyrics and a cover
const NOTHING = "Lookups/E2E Lookup - Nothing Online.wav"; // nothing, and the lookups find nothing either
const NOT_AUDIO = "not-audio.wav"; // text named .wav: never listed
const ESCAPE = "Escape.wav"; // a link out of the folder: never listed
const NOT_INSIDE = "Not a path inside the music folder";

const fileRow = (page, path) => page.locator("#music-rows tr", { hasText: path });

/** Sign in as the host and open the music page, with the folder listed. */
async function openMusic(open, seed, options) {
  const host = await open("host", options);
  await seed.host(host.context);
  await host.page.goto("/music.html");
  await expect(host.page.locator("#music-table")).toBeVisible();
  await expect(host.page.locator("#import-key"), "a host imports on their session, without the key").toBeHidden();
  return host;
}

/** Search the catalog on `page` (player.html) until `title` is listed as playable; the song's id. */
async function playable(page, title) {
  const listed = page.locator("#song-list li", { hasText: title });
  const badges = new Set();
  await expect
    .poll(
      async () => {
        await page.goto("/player.html");
        await page.locator("#song-search").fill(title);
        await expect(listed).toHaveCount(1);
        badges.add((await listed.textContent()).trim());
        return listed.locator("a").count();
      },
      { message: `${title} becomes playable`, timeout: 15 * 60_000, intervals: [5_000] },
    )
    .toBe(1);
  await expect(listed, "it came with its lyrics").toContainText("lyrics");
  const href = await listed.locator("a").getAttribute("href");
  return { song: new URL(href, "http://x/").searchParams.get("id"), badges: [...badges] };
}

test("the host finds what their music lacks, imports the chosen songs, and a player sings one", async ({ open, seed }) => {
  test.setTimeout(25 * 60_000); // two songs through separation on the CPU
  const { page } = await openMusic(open, seed);
  await expect(page.locator("#status")).toHaveText("3 files");
  for (const path of [NOT_AUDIO, ESCAPE]) await expect(fileRow(page, path), `${path} is not listed`).toHaveCount(0);

  // what each file already has
  const ready = fileRow(page, READY), found = fileRow(page, FOUND), nothing = fileRow(page, NOTHING);
  await expect(ready.locator("td").nth(3)).toHaveText("Timed lyrics (lrc file)");
  await expect(ready.locator("td.cover img")).toBeVisible();
  await expect(ready.getByRole("button", { name: "Find missing" }), "nothing to look up").toHaveCount(0);
  await expect(found.locator("td").nth(3)).toHaveText("No lyrics");

  // look up what two of them lack: one is found, the other is not
  await page.locator("#find-all").click();
  await expect(page.locator("#status")).toHaveText("Looked up 2 files.", { timeout: 60_000 });
  await expect(found.locator("td").nth(4)).toHaveText("Found");
  await expect(found.locator("td").nth(3)).toHaveText("Timed lyrics found (LRCLIB, 8 lines)");
  await expect(found.locator("td.cover img")).toHaveAttribute("src", /\/api\/v1\/music\/found-art\?/);
  await expect(nothing.locator("td").nth(4)).toHaveText("No lyrics or art found");

  // import the two that have lyrics
  await ready.getByRole("checkbox").check();
  await found.getByRole("checkbox").check();
  await expect(page.locator("#import-selected")).toHaveText("Import 2 selected");
  await page.locator("#import-selected").click();
  // a second run on the same stack finds them already there
  const done = /^(Imported: getting it ready to sing|Already in your library)$/;
  await expect(ready.locator("td").nth(5)).toHaveText(done);
  await expect(found.locator("td").nth(5)).toHaveText(done);
  await expect(page.locator("#status")).toHaveText(/^2 (imported|already there)$/);
  const fresh = (await page.locator("#status").textContent()) === "2 imported";

  // a player in another browser sees them go through processing, then sings the one whose lyrics were looked up
  const player = await open("host", { mic: held() });
  await seed.account(player.context);
  await playable(player.page, "One Note Ready");
  const { song } = await playable(player.page, "Found Online");
  const cover = await player.context.request.get(`/api/v1/songs/${song}/cover`);
  expect(cover.status(), "the cover the lookup found came with it").toBe(200);

  // An import separates with the "high" model, whose vocals keep nothing of a synthesised tone (no notes); the host has
  // it separated again with "fast", as the add page lets an upload choose, and the notes are found
  const melody = async () => (await (await player.context.request.get(`/data/melody/${song}`)).json()).length;
  if (fresh) expect(await melody(), "the high model's vocals of a synthesised tone").toBe(0);
  const again = await page.evaluate(async (song) => {
    const res = await fetch(`/api/v1/songs/${song}/reprocess`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ quality: "fast" }) });
    return res.status;
  }, song);
  expect(again).toBe(202);
  await expect.poll(melody, { message: "the notes of the fast separation", timeout: 10 * 60_000, intervals: [3_000] }).toBeGreaterThan(0);

  await player.page.goto(`/player.html?id=${song}`);
  await expect(player.page.locator("#player")).toBeVisible();
  await player.page.locator("#mic").click();
  await player.page.locator("#play").click();
  await expect(player.page.locator(".lyric-line.active")).toContainText(/la\d/);
  await expect(player.page.locator("#results")).toBeVisible({ timeout: 60_000 });
  await expect(player.page.locator("#saved")).not.toHaveText("");
  expect(parseInt(await player.page.locator("#final-score").textContent(), 10), "an in-tune take scores well").toBeGreaterThan(60);
});

test("paths outside the music folder, or not audio, are refused", async ({ open, seed }) => {
  const refused = [/^400 (POST|GET) \/api\/v1\/music\/(enrich|art)/, /status of 400/];
  const { page } = await openMusic(open, seed, { allow: refused });
  // from the page, as the page's own requests are sent (the same origin, on the host's session)
  const call = (path, body) =>
    page.evaluate(async ([path, body]) => {
      const res = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
      return { status: res.status, body: await res.json() };
    }, [path, body]);

  const imported = await call("/api/v1/music/import", { paths: ["../outside.wav", "/etc/hostname", ESCAPE, NOT_AUDIO, "Ready/missing.wav"] });
  expect(imported.status).toBe(200);
  expect(imported.body.results.map((r) => [r.path, r.status, r.reason])).toEqual([
    ["../outside.wav", "failed", NOT_INSIDE],
    ["/etc/hostname", "failed", NOT_INSIDE],
    [ESCAPE, "failed", NOT_INSIDE],
    [NOT_AUDIO, "failed", "Not readable audio"],
    ["Ready/missing.wav", "failed", "Not readable audio"],
  ]);
  expect(await call("/api/v1/music/enrich", { path: "../outside.wav" })).toEqual({ status: 400, body: { detail: NOT_INSIDE } });
  expect(await call(`/api/v1/music/art?path=${encodeURIComponent("../../etc/hostname")}`)).toEqual({ status: 400, body: { detail: NOT_INSIDE } });
});

test("an empty music folder, and a search that matches nothing, list no songs", async ({ open, seed }) => {
  const { page } = await openMusic(open, seed);
  await page.locator("#filter").fill("no such song anywhere");
  await expect(page.locator("#status")).toHaveText("0 files");
  await expect(page.locator("#music-rows tr")).toHaveCount(0);
  await expect(page.locator("#import-selected")).toBeDisabled();

  // the stack has one folder, and it is not empty: the folder's listing is answered empty, as the server answers one
  await page.route("**/api/v1/music?*", (route) => route.fulfill({ json: { configured: true, total: 0, files: [] } }));
  await page.route("**/api/v1/music", (route) => route.fulfill({ json: { configured: true, total: 0, files: [] } }));
  await page.reload();
  await expect(page.locator("#music-table")).toBeVisible();
  await expect(page.locator("#status")).toHaveText("0 files");
  await expect(page.locator("#music-rows tr")).toHaveCount(0);
  await expect(page.locator("#find-all")).toBeHidden();
  await expect(page.locator("#import-selected")).toBeDisabled();
  await expect(page.locator("#not-set")).toBeHidden();
});
