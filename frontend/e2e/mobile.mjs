// The phone's pages (remote.html, phone.html) at phone sizes, in a real browser: every control is a tap target of at
// least 44 x 44 CSS px, nothing scrolls sideways, and the page's main action stays in the thumb's reach, the lower half of
// the screen, wherever the page is scrolled (karaoke-frontend.15, design audit P4, R2).
// Needs playwright, like smoke.mjs: PLAYWRIGHT_CHANNEL=chrome node e2e/mobile.mjs
import { chromium } from "playwright";
import http from "node:http";
import { serveFile } from "./static.mjs";
import { until } from "./poll.mjs";
const root = new URL("..", import.meta.url).pathname;
const PORT = 8097, ORIGIN = `http://127.0.0.1:${PORT}`;
const srv = http.createServer((q, r) => serveFile(root, q.url, r)).listen(PORT);

const SIZES = [[390, 844, "phone"], [320, 568, "small phone"], [844, 390, "phone on its side"]];
const MIN = 44; // px: the smallest tap target a thumb hits reliably (WCAG 2.5.5, Apple's guidelines)

// What the game server answers the remote: a night under way, three turns waiting, and a song library
const turn = (id, status, singers) => ({ entry_id: id, song_id: `s${id}`, title: `Tune ${id}`, artist: "Nobody", singers, status });
const QUEUE = { version: 1, host: true, turns: [turn("1", "singing", ["Ann"]), turn("2", "waiting", ["Bob", "Cat"]), turn("3", "waiting", []), turn("4", "waiting", ["Dee"])] };
const SONGS = ["one", "two", "three"].map((n, i) => ({ song_id: `s${i}`, title: `Tune ${n}`, artist: "Nobody", status: "completed", has_lyrics: true }));
const json = (body) => (route) => route.fulfill({ contentType: "application/json", body: JSON.stringify(body) });

const browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL || undefined, args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] });
const problems = [];

/** The page's controls smaller than a thumb, and anything wider than the screen. */
const measure = (min) => {
  const shown = (e) => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden";
  const name = (e) => e.id ? `#${e.id}` : `${e.tagName.toLowerCase()} "${(e.textContent || e.getAttribute("aria-label") || "").trim().slice(0, 30)}"`;
  const small = [];
  for (const control of document.querySelectorAll("button, a[href], input:not([type=hidden]), select, textarea")) {
    if (!shown(control)) continue;
    // a checkbox is tapped through its label
    const target = control.matches("input[type=checkbox], input[type=radio]") ? control.closest("label") ?? control : control;
    const box = target.getBoundingClientRect();
    if (box.width < min || box.height < min) small.push(`${name(control)} ${Math.round(box.width)}x${Math.round(box.height)}`);
  }
  const wide = document.documentElement.scrollWidth > window.innerWidth;
  return { small, wide };
};

/** Where the main action is, scrolled to the top and to the end: on screen, and its middle in the screen's lower half. */
const reach = (selector) => {
  const at = () => {
    const box = document.querySelector(selector).getBoundingClientRect();
    const middle = box.top + box.height / 2;
    return box.top < 0 || box.bottom > window.innerHeight ? "off screen" : middle < window.innerHeight / 2 ? `${Math.round(middle)}px down, in the top half` : null;
  };
  window.scrollTo(0, 0);
  const top = at();
  window.scrollTo(0, document.documentElement.scrollHeight);
  const end = at();
  window.scrollTo(0, 0);
  return [top && `at the top of the page ${top}`, end && `at the end of the page ${end}`].filter(Boolean);
};

async function check(page, what, actions) {
  for (const [width, height, size] of SIZES) {
    await page.setViewportSize({ width, height });
    const { small, wide } = await page.evaluate(measure, MIN);
    for (const s of small) problems.push(`${what}, ${size} (${width}x${height}): ${s}, under ${MIN}x${MIN}`);
    if (wide) problems.push(`${what}, ${size} (${width}x${height}): scrolls sideways`);
    for (const action of actions) for (const where of await page.evaluate(reach, action)) problems.push(`${what}, ${size} (${width}x${height}): ${action} ${where}`);
  }
}

const context = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
const page = await context.newPage();
page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
await page.route("**/api/v1/queue", json(QUEUE));
await page.route(/\/api\/v1\/songs(\?|$)/, json(SONGS));
await page.route("**/api/v1/me", json(null));

await page.goto(`${ORIGIN}/remote.html`);
await until(page, () => document.querySelectorAll("#remote-queue li").length === 3);
await page.fill("#remote-search", "tune"); // the results list, with its Add buttons
await until(page, () => document.querySelectorAll("#remote-results li").length > 0);
await check(page, "remote", ["#remote-next"]);

await page.goto(`${ORIGIN}/phone.html#room=r&token=t`);
await page.waitForSelector("#start-mic", { state: "visible" });
// layout only (no player here to connect to): every control the page can show, at once
await page.evaluate(() => { for (const id of ["camera-box", "record-box", "stop", "level"]) document.getElementById(id).hidden = false; });
await check(page, "phone", ["#start-mic", "#stop"]);

await browser.close(); srv.close();
if (problems.length) {
  console.error(problems.join("\n"));
  process.exit(1);
}
console.log("MOBILE OK");
