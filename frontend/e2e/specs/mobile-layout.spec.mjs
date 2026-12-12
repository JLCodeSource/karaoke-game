// The pages a phone opens (remote.html, phone.html, player.html) at phone sizes (karaoke-frontend.15 and .16, design audit
// P4, R2): every control is a tap target of at least 44 x 44 CSS px, nothing scrolls sideways, and the page's main action
// stays in the thumb's reach, the lower half of the screen, wherever the page is scrolled.
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";
import { openPlayer } from "../harness/player.mjs";

/** The phone held upright, a small phone, and a phone on its side. */
const SIZES = [
  { width: 390, height: 844, size: "phone" },
  { width: 320, height: 568, size: "small phone" },
  { width: 844, height: 390, size: "phone on its side" },
];
const MIN = 44; // px: the smallest tap target a thumb hits reliably (WCAG 2.5.5, Apple's guidelines)

/** The controls under `scope` smaller than a thumb (a checkbox measured by its label), and whether the page is wider than
 * the screen. */
const measure = ({ min, scope }) => {
  const shown = (e) => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden";
  const name = (e) => (e.id ? `#${e.id}` : `${e.tagName.toLowerCase()} "${(e.textContent || e.getAttribute("aria-label") || "").trim().slice(0, 30)}"`);
  const small = [];
  for (const control of document.querySelector(scope).querySelectorAll("button, a[href], input:not([type=hidden]), select, textarea")) {
    if (!shown(control)) continue;
    const target = control.matches("input[type=checkbox], input[type=radio]") ? (control.closest("label") ?? control) : control;
    const box = target.getBoundingClientRect();
    if (box.width < min || box.height < min) small.push(`${name(control)} ${Math.round(box.width)}x${Math.round(box.height)}`);
  }
  return { small, wide: document.documentElement.scrollWidth > window.innerWidth };
};

/** Where the main action is, scrolled to the top and to the end: on screen, and its middle in the screen's lower half. */
const reach = (selector) => {
  const at = () => {
    const box = document.querySelector(selector).getBoundingClientRect();
    const middle = box.top + box.height / 2;
    if (box.top < 0 || box.bottom > window.innerHeight) return "off screen";
    return middle < window.innerHeight / 2 ? `${Math.round(middle)}px down, in the top half` : null;
  };
  window.scrollTo(0, 0);
  const top = at();
  window.scrollTo(0, document.documentElement.scrollHeight);
  const end = at();
  window.scrollTo(0, 0);
  return [top && `at the top of the page ${top}`, end && `at the end of the page ${end}`].filter(Boolean);
};

/** Everything wrong with the page at each size: small controls (under `scope`), sideways scroll, a main action out of
 * reach. */
async function problems(page, actions, scope = "body") {
  const found = [];
  for (const { width, height, size } of SIZES) {
    await page.setViewportSize({ width, height });
    const where = `${size} (${width}x${height})`;
    const { small, wide } = await page.evaluate(measure, { min: MIN, scope });
    found.push(...small.map((s) => `${where}: ${s}, under ${MIN}x${MIN}`));
    if (wide) found.push(`${where}: scrolls sideways`);
    for (const action of actions) found.push(...(await page.evaluate(reach, action)).map((w) => `${where}: ${action} ${w}`));
  }
  return found;
}

test("the remote is thumb-sized: the queue's buttons, the search's Add buttons, and Next at the bottom", async ({ open, seed }) => {
  const song = await seed.song("Harness Test Tune");
  const remote = await open("remote");
  await seed.host(remote.context); // a host's phone has earlier, later and remove buttons on every turn
  const queued = [];
  for (const singers of [["Ann"], ["Bob", "Cat"], []]) {
    const res = await remote.context.request.post("/api/v1/queue", { data: { song_id: song, singers } });
    expect(res.status(), `queueing a turn: ${await res.text()}`).toBe(201);
    queued.push((await res.json()).entry_id);
  }
  try {
    await remote.page.goto("/remote.html");
    await expect(remote.page.locator("#remote-queue li button").first()).toBeVisible();
    await remote.page.locator("#remote-search").fill("Harness");
    await expect(remote.page.locator("#remote-results li button").first()).toBeVisible();
    expect(await problems(remote.page, ["#remote-next"]), "the remote at phone sizes").toEqual([]);
  } finally {
    for (const id of queued) await remote.context.request.delete(`/api/v1/queue/${id}`); // the next test starts from its own queue
  }
});

test("the phone microphone page is thumb-sized: Start, then Stop, at the bottom", async ({ open }) => {
  const phone = await open("phone", { allow: SIGNED_OUT });
  // a join link's room and code: the page draws its controls before it connects, which needs a tap
  await phone.page.goto("/phone.html#room=layout&token=layout");
  await expect(phone.page.locator("#start-mic")).toBeVisible();
  // layout only: every control the page can show, at once
  await phone.page.evaluate(() => {
    for (const id of ["camera-box", "record-box", "stop", "level"]) document.getElementById(id).hidden = false;
  });
  expect(await problems(phone.page, ["#start-mic", "#stop"]), "the phone page at phone sizes").toEqual([]);
});

test("the player on a phone: Play and the microphone in thumb reach, without scrolling to them", async ({ open, seed }) => {
  const song = await seed.song("Harness Test Tune");
  const { page } = await open("phone", { allow: SIGNED_OUT });
  await openPlayer(page, song);
  // the player's finer controls (the queue's arrows, the stem mixer) are a separate bead: here, the transport row
  expect(await problems(page, ["#play", "#mic"], ".transport"), "the player at phone sizes").toEqual([]);
});

/** The controls in the page's main that the fixed bar covers once the page is scrolled to its end. */
const underTheBar = () => {
  window.scrollTo(0, document.documentElement.scrollHeight);
  const bar = document.querySelector(".transport").getBoundingClientRect();
  return [...document.querySelectorAll("main button, main select, main summary, main input")]
    .filter((e) => !e.closest(".transport") && e.checkVisibility()) // a shut drawer's contents still have boxes
    .filter((e) => { const box = e.getBoundingClientRect(); return box.bottom > bar.top && box.top < bar.bottom && box.right > bar.left && box.left < bar.right; })
    .map((e) => e.id || e.textContent.trim().slice(0, 30));
};

test("nothing on the playing page hides under its bar", async ({ open, seed }) => {
  const song = await seed.song("Harness Test Tune");
  const { page } = await open("phone", { allow: SIGNED_OUT });
  await openPlayer(page, song);
  for (const { width, height, size } of SIZES) {
    await page.setViewportSize({ width, height });
    expect(await page.evaluate(underTheBar), `${size}: controls under the bar`).toEqual([]);
    const room = await page.evaluate(() => [parseFloat(getComputedStyle(document.querySelector("main")).paddingBottom), document.querySelector(".transport").getBoundingClientRect().height]);
    expect(room[0], `${size}: the page ends with room for the bar`).toBeGreaterThanOrEqual(room[1]);
  }
  await page.setViewportSize(SIZES[0]);
  expect((await page.locator(".transport").boundingBox()).height, "one row").toBeLessThanOrEqual(72);
});
