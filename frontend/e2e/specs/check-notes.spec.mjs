// "Check the notes" (melody.html) on the real pipeline: a host corrects a song's notes and saves them, and a player in
// another browser is scored against the corrected notes. Then two hosts saving the same song's notes at once.
import { test, expect } from "../harness/fixtures.mjs";
import { held, oneNote, ONE_PITCH } from "../harness/wav.mjs";
import { openPlayer, sing } from "../harness/player.mjs";

const SONG = oneNote(); // one pitch throughout, so a held microphone is in tune (or not) on every note
const TRITONE = 6; // far enough off key that the score tells it apart (an octave would count as in tune)
const SAVED = "Saved: the player now scores against these notes.";
/** The browser's own reports of the refused save (412), which the second host's page expects and explains. */
const STALE_SAVE = [/^412 PUT \/api\/v1\/songs\/[^/]+\/melody$/, /status of 412 \(Precondition Failed\)/];
const NOT_SAVED = "Not saved: someone else saved this song's notes after you opened this page. Reload to see their changes.";

/** The song's notes as the server keeps them: the extracted ones, and the corrections (or null). */
const versions = async (page, song) => (await page.request.get(`/api/v1/songs/${song}/melody`)).json();

/** Each note's [start, pitch], its pitch raised by `raise(i)` semitones: what a check of saved notes compares. */
const placed = (notes, raise = () => 0) => notes.map((n, i) => [n.start, n.pitch + raise(i)]);

/** Open the melody page for `song` on a host's `page`, and wait for its notes and the vocal's analysis. */
async function openNotes(page, song) {
  await page.goto(`/melody.html?id=${song}`);
  await expect(page.locator("#status")).toHaveText(/notes look doubtful/, { timeout: 60_000 });
  await expect(page.locator("#api-key"), "a host saves on their session, without the key").toBeHidden();
}

/** Click note `note` on the page's roll (the view starts at 0 s and spans 12 s; the pitch range is the loaded notes' ±3). */
async function clickNote(page, note, notes) {
  const pitches = notes.map((n) => n.pitch);
  const lo = Math.min(...pitches) - 3, hi = Math.max(...pitches) + 3;
  const box = await page.locator("#roll").boundingBox();
  const rowH = box.height / (hi - lo + 1);
  await page.locator("#roll").click({
    position: { x: ((note.start + note.duration / 2) / 12) * box.width, y: box.height - (note.pitch - lo + 1) * rowH + rowH / 2 },
  });
}

/** From the page, as its own requests are sent: drop the song's corrections. */
const revert = (page, song) => page.evaluate(async (song) => (await fetch(`/api/v1/songs/${song}/melody`, { method: "DELETE" })).status, song);

/** A signed-in host in a new browser with the melody page open on `song`; `fresh` first drops corrections left by an
 * earlier run on the same stack. */
async function hostOn(open, seed, song, { fresh = false, allow = [] } = {}) {
  const host = await open("host", { allow });
  await seed.host(host.context);
  if (fresh) {
    await host.page.goto("/melody.html");
    expect(await revert(host.page, song)).toBe(204);
  }
  await openNotes(host.page, song);
  return host;
}

test("a host moves and deletes notes and saves; a player is scored against the corrected notes", async ({ open, seed }) => {
  test.setTimeout(20 * 60_000); // the song may go through separation on the CPU first
  const song = await seed.song("Notes To Correct", SONG);
  const host = await hostOn(open, seed, song, { fresh: true });
  const { original, edited } = await versions(host.page, song);
  expect(edited).toBeNull();
  expect(original.length, "the pipeline found the song's notes").toBeGreaterThanOrEqual(6);

  // delete the last note, then move every other note up a tritone
  const last = original.at(-1);
  await clickNote(host.page, last, original);
  await expect(host.page.locator("#delete")).toBeEnabled();
  await host.page.keyboard.press("Delete");
  for (const note of original.slice(0, -1)) {
    await clickNote(host.page, note, original);
    for (let i = 0; i < TRITONE; i++) await host.page.keyboard.press("ArrowUp");
  }
  await expect(host.page.locator("#save")).toBeEnabled();
  await host.page.locator("#save").click();
  await expect(host.page.locator("#status")).toHaveText(SAVED);
  await expect(host.page.locator("#revert")).toBeVisible();

  // the server keeps both: the extracted notes, and the corrections the player now uses
  const after = await versions(host.page, song);
  expect(after.original).toEqual(original);
  expect(placed(after.edited)).toEqual(placed(original.slice(0, -1), () => TRITONE));

  // a player in another browser, holding the corrected pitch, sings in tune: against the extracted notes it is a tritone off
  const player = await open("host", { mic: held(ONE_PITCH + TRITONE) });
  await seed.account(player.context);
  const payload = await (await player.context.request.get(`/songs/${song}`)).json(); // what the player loads
  expect(payload.melody_edited).toBe(true);
  expect(payload.melody_notes.map((n) => n.pitch), "the player is sent the corrected notes").toEqual(after.edited.map((n) => n.pitch));
  await openPlayer(player.page, song);
  const take = await sing(player.page);
  expect(take.final, "in tune with the corrected notes").toBeGreaterThan(60);

  // the host reverts, and the player is back on the extracted notes
  await host.page.locator("#revert").click();
  await expect(host.page.locator("#status")).toHaveText("Back to the notes as they were extracted.");
  expect((await versions(host.page, song)).edited).toBeNull();
});

test("two hosts save the same song's notes: the second, whose page is behind, is told and saves after a reload", async ({ open, seed }) => {
  test.setTimeout(20 * 60_000);
  const song = await seed.song("Notes Saved Twice", SONG);
  const first = await hostOn(open, seed, song, { fresh: true });
  const second = await hostOn(open, seed, song, { allow: STALE_SAVE });
  const { original } = await versions(first.page, song);

  // the first host deletes the first note and saves
  await clickNote(first.page, original[0], original);
  await first.page.keyboard.press("Delete");
  await first.page.locator("#save").click();
  await expect(first.page.locator("#status")).toHaveText(SAVED);

  // the second host, whose page still shows every note, moves the second note up and saves: refused, and told why
  await clickNote(second.page, original[1], original);
  await second.page.keyboard.press("ArrowUp");
  await second.page.locator("#save").click();
  await expect(second.page.locator("#status")).toHaveText(NOT_SAVED);
  const afterFirst = original.slice(1);
  expect(placed((await versions(first.page, song)).edited), "the first host's save stands").toEqual(placed(afterFirst));

  // the second host reloads, sees the first host's correction, and makes their own on top of it
  await openNotes(second.page, song);
  await clickNote(second.page, afterFirst[0], afterFirst);
  await second.page.keyboard.press("ArrowUp");
  await second.page.locator("#save").click();
  await expect(second.page.locator("#status")).toHaveText(SAVED);
  const { edited } = await versions(first.page, song);
  expect(placed(edited), "both corrections are kept").toEqual(placed(afterFirst, (i) => (i === 0 ? 1 : 0)));
  expect(await revert(first.page, song)).toBe(204);
});
