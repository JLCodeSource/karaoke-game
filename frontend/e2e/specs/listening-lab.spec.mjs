// The listening lab (lab.html) on the real pipeline: a song separated by two options, played blind under letters, switched
// at the same spot and rated; then the better-rated option is made the song's own, and the player plays and scores it.
import { test, expect } from "../harness/fixtures.mjs";
import { held, oneNote, ONE_PITCH } from "../harness/wav.mjs";
import { openPlayer, sing } from "../harness/player.mjs";

const API_KEY = process.env.KARAOKE_API_KEY || "e2e-api-key";
const READY = "Press a letter to listen, press another to switch at the same spot.";

/** The song's separation options, and the active one. */
const stems = async (request, song) => (await request.get(`/api/v1/songs/${song}/stems`)).json();

/** Wait until the song's processing has finished. */
const processed = (request, song) =>
  expect.poll(async () => (await (await request.get(`/songs/${song}/status`)).json()).status, {
    message: "the song's processing", timeout: 10 * 60_000, intervals: [3_000],
  }).toBe("completed");

/** What the lab's audio element plays: the option, the stem's route, and where it is. */
const playing = (page) => page.locator("#audio").evaluate((audio) => {
  const url = new URL(audio.src);
  return { option: url.searchParams.get("option"), route: url.pathname.split("/")[2], time: audio.currentTime, paused: audio.paused, ready: audio.readyState >= 1 };
});

/** The option each letter plays: press it and read the audio's source. */
async function lettersOf(page) {
  const letters = {};
  for (const button of await page.locator("#choices button").all()) {
    await button.click();
    letters[(await button.textContent()).trim()] = (await playing(page)).option;
  }
  return letters;
}

test("the lab plays two separations blind and switches at the same spot; the player plays the one chosen", async ({ open, seed }) => {
  test.setTimeout(20 * 60_000); // the song may go through separation on the CPU twice
  const song = await seed.song("Separated Twice", oneNote());

  // the song gets a second separation option, "high", besides the "fast" it was uploaded with; "high" becomes active
  const listener = await open("host");
  await seed.account(listener.context, "Listener");
  const again = await listener.context.request.post(`/api/v1/songs/${song}/reprocess`, { headers: { "X-API-Key": API_KEY }, data: { quality: "high" } });
  expect(again.status(), await again.text()).toBe(202);
  await processed(listener.context.request, song);
  const before = await stems(listener.context.request, song);
  expect(before.options.toSorted()).toEqual(["fast", "high"]);
  expect(before.active).toBe("high");

  // opened for the song (?id=), the lab offers the two options under letters
  const { page } = listener;
  await page.goto(`/lab.html?id=${song}`);
  await expect(page.locator("#status")).toHaveText(READY);
  await expect(page.locator("#song")).toHaveValue(song);
  await expect(page.locator("#choices button")).toHaveText(["A", "B"]);
  const letters = await lettersOf(page);
  expect(Object.values(letters).toSorted(), "each letter plays one of the options").toEqual(["fast", "high"]);

  // the vocals play on; switching letters carries on from the same spot. The excerpt is the whole 7 s song, looped, so
  // each switch waits for a spot well inside it.
  for (const letter of ["A", "B", "A"]) {
    await expect.poll(async () => { const { time } = await playing(page); return time > 1.5 && time < 4; }, { message: "the vocals play" }).toBe(true);
    const was = (await playing(page)).time;
    await page.getByRole("button", { name: letter, exact: true }).click();
    await expect.poll(async () => { const now = await playing(page); return now.option === letters[letter] && now.ready; }).toBe(true);
    const now = await playing(page);
    expect(now.route).toBe("vocals");
    expect(now.paused, `${letter} carries on playing`).toBe(false);
    expect(now.time, `${letter} starts where the last letter was`).toBeGreaterThanOrEqual(was - 0.25);
    expect(now.time).toBeLessThan(was + 1.5);
  }

  // the backing track is the other stem of the same options
  await page.locator("#stem").selectOption("backing");
  await page.getByRole("button", { name: "A", exact: true }).click();
  await expect.poll(async () => (await playing(page)).route).toBe("accompaniment");

  // the listener rates each letter (fast is cleaner here); a saved rating reveals the letter's option
  const scores = { fast: "5", high: "2" };
  for (const [letter, option] of Object.entries(letters)) {
    await page.getByRole("button", { name: letter, exact: true }).click();
    await page.locator("#score").selectOption(scores[option]);
    await page.locator("#save").click();
    await expect(page.locator("#status")).toHaveText("Saved");
    await expect(page.getByRole("button", { name: new RegExp(`^${letter} · `) })).toHaveText(`${letter} · ${option === "fast" ? "Fast" : "High"}`);
  }
  const { ratings } = await (await listener.context.request.get(`/api/v1/ratings?song_id=${song}&limit=2`)).json();
  expect(ratings.map((r) => [r.option, r.stem, r.score]).toSorted()).toEqual([["fast", "backing", 5], ["high", "backing", 2]]);

  // a host makes the better-rated option the song's own, and its notes are made again from its vocals
  const preferred = ratings.toSorted((a, b) => b.score - a.score)[0].option;
  const host = await open("host");
  await seed.host(host.context);
  await host.page.goto(`/lab.html?id=${song}`);
  const chose = await host.page.evaluate(async ({ song, option }) => (await fetch(`/api/v1/songs/${song}/stems/active`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ option }),
  })).status, { song, option: preferred });
  expect(chose).toBe(202);
  await processed(host.context.request, song);
  expect((await stems(host.context.request, song)).active).toBe(preferred);

  // a player opens the song: the separation selector shows the chosen option, and singing scores against its notes
  const player = await open("host", { mic: held(ONE_PITCH) });
  await seed.account(player.context);
  await openPlayer(player.page, song);
  await expect(player.page.locator("#stems")).toHaveValue(preferred);
  const take = await sing(player.page);
  expect(take.final, "in tune with the notes of the chosen separation").toBeGreaterThan(60);
});
