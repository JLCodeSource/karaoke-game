// Solo singing in the player, signed in: the same player sings a seeded song twice, in tune and off key. The playhead and
// lyrics move, the live score, judgements and combo react to the singing, the key change works under the page policy, and
// both results reach the song's leaderboard and the player's history. Ported from smoke.mjs's player checks.
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";

// A song sung on one pitch, so a microphone that starts at any moment is in tune (or off key) on every note
const PITCH = 62;
const SONG = Array.from({ length: 8 }, (_, i) => ({ pitch: PITCH, start: 1 + i * 0.6, duration: 0.5 }));
const held = (pitch) => [{ pitch, start: 0, duration: 9 }]; // the fake microphone loops this
const IN_TUNE = held(PITCH), OFF_KEY = held(PITCH + 6); // a tritone off: no octave error makes it right

/** Sign `context` in as `account` (made by seed.account in another browser). */
async function signIn(context, account) {
  const res = await context.request.post("/api/v1/sessions", { data: account });
  expect(res.status(), await res.text()).toBe(200);
}

/** Open the song in the player on `page`, and wait for the player to show. */
async function openPlayer(page, song) {
  await page.goto(`/player.html?id=${song}`);
  await expect(page.locator("#player")).toBeVisible();
}

/** Sing the song through once in `page`; what the results panel and the live view showed. */
async function sing(page, song) {
  await openPlayer(page, song);
  await page.locator("#mic").click();
  await page.locator("#play").click();
  // the playhead advances and a lyric line lights up
  await expect.poll(async () => parseFloat(await page.locator("#roll").getAttribute("data-time")), { message: "playhead" }).toBeGreaterThan(1);
  await expect(page.locator(".lyric-line.active")).toBeVisible();
  let liveScore = 0, comboShown = false;
  const deadline = Date.now() + 60_000; // the song is 7 s: a missing results panel fails here, not at the test's timeout
  while (!(await page.locator("#results").isVisible())) {
    if (Date.now() > deadline) throw new Error("the results panel never showed after the song");
    liveScore = Math.max(liveScore, parseInt(await page.locator("#score").textContent(), 10) || 0);
    comboShown ||= /\bshow\b/.test((await page.locator("#combo-flash").getAttribute("class")) ?? "");
    await page.waitForTimeout(100);
  }
  // the save is answered after the panel shows: wait for its message rather than read it at once
  await expect(page.locator("#saved")).not.toHaveText("");
  return {
    liveScore, comboShown,
    final: parseInt(await page.locator("#final-score").textContent(), 10),
    tally: await page.locator("#judgement-tally").textContent(),
    combo: await page.locator("#combo-result").textContent(),
    saved: await page.locator("#saved").textContent(),
  };
}

test("a signed-in player sings in tune, then off key: the score tells them apart and both are saved", async ({ open, seed }) => {
  test.setTimeout(20 * 60_000); // the song goes through separation on the first run
  const song = await seed.song("Harness One Note", SONG);

  const inTune = await open("host", { mic: IN_TUNE });
  const account = await seed.account(inTune.context);
  const good = await sing(inTune.page, song);
  expect(good.liveScore, "the live score rises while singing in tune").toBeGreaterThan(30);
  expect(good.comboShown, "an in-tune run shows a combo").toBe(true);
  expect(good.final).toBeGreaterThan(60);
  expect(good.tally).toMatch(/Perfect|Great/);
  expect(good.combo).toMatch(/\d/);
  expect(good.saved).not.toBe("");

  const offKey = await open("host", { mic: OFF_KEY });
  await signIn(offKey.context, account);
  const bad = await sing(offKey.page, song);
  expect(bad.final, "off key scores lower than in tune").toBeLessThan(good.final - 30);
  expect(bad.tally).toMatch(/Miss/);
  expect(bad.saved).not.toBe("");

  // the song's leaderboard keeps the player's best; their history has both takes
  const board = await (await inTune.context.request.get(`/api/v1/songs/${song}/leaderboard`)).json();
  expect(board.entries).toContainEqual(expect.objectContaining({ name: account.name, score: good.final }));
  await expect(inTune.page.locator("#board")).toContainText(account.name);
  const history = await (await inTune.context.request.get("/api/v1/me/performances")).json();
  const scores = (history.performances ?? history.entries ?? history).filter((p) => p.song_id === song).map((p) => p.score);
  expect(scores.sort((a, b) => a - b)).toEqual([bad.final, good.final].sort((a, b) => a - b));
});

test("the key change works under the page policy", async ({ open, seed }) => {
  const song = await seed.song("Harness One Note", SONG);
  const { page } = await open("host", { allow: SIGNED_OUT });
  await openPlayer(page, song);
  // the pitch shifter is a WASM audio worklet made from a blob, which a strict page policy can forbid
  await page.locator("#key-up").click();
  await expect(page.locator("#key-value")).not.toHaveText("Original key");
  await page.waitForTimeout(2500); // the shifter loads on the first change; a refusal shows in #status and the console
  await expect(page.locator("#status")).not.toHaveText(/Key change unavailable|cannot change the key/);
  await page.locator("#key-down").click();
  // a shifter the policy stalls never answers (no error, no console message), so ask it for its latency
  const latency = await page.evaluate(() => Promise.race([(async () => {
    const { default: SignalsmithStretch } = await import("/vendor/signalsmith-stretch/SignalsmithStretch.mjs");
    const node = await SignalsmithStretch(new AudioContext());
    return node.latency();
  })(), new Promise((resolve) => setTimeout(() => resolve(null), 5000))]));
  expect(latency, "the key shifter (WASM audio worklet) did not start under the page policy").not.toBeNull();
});

test("at phone width the player keeps its order and never scrolls sideways", async ({ open, seed }) => {
  const song = await seed.song("Harness One Note", SONG);
  const { page } = await open("phone", { allow: SIGNED_OUT });
  await openPlayer(page, song);
  await page.evaluate(() => { document.getElementById("phone-box").hidden = false; }); // layout only: no phone session here
  const tops = await page.evaluate(() => ["roll", "lyrics", "play", "phone-box"].map((id) => document.getElementById(id).getBoundingClientRect().top));
  expect(tops.every((v, i) => i === 0 || v > tops[i - 1]), `top of roll, lyrics, play, phone box: ${tops}`).toBe(true);
  const wide = await page.evaluate(() => [...document.querySelectorAll("body *")].filter((e) => e.getBoundingClientRect().right > window.innerWidth + 1 && e.offsetParent).map((e) => e.id || e.tagName));
  expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth), `wider than the screen: ${wide}`).toBe(false);
});
