import { chromium } from "playwright";
import http from "node:http";
import { serveFile } from "./static.mjs";
const root = new URL("..", import.meta.url).pathname;
const srv = http.createServer((q, r) => serveFile(root, q.url, r)).listen(8099);
// PLAYWRIGHT_CHANNEL=chrome uses the installed Chrome instead of a downloaded browser (CI, scripts/test-changed.sh)
const b = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL || undefined, args: ["--autoplay-policy=no-user-gesture-required"] });
const p = await b.newPage({ viewport: { width: 1000, height: 760 } });
const errs = []; let at = "player"; // the page being visited, named in every error
p.on("pageerror", (e) => errs.push(`${at}: ${e.message}`)); p.on("console", (m) => m.type() === "error" && errs.push(`${at}: ${m.text()}`));
p.on("response", (r) => r.status() >= 400 && errs.push(`${at}: ${r.status()} ${new URL(r.url()).pathname}`)); // say which file

// Player in mock mode with a pretend singer: playback, lyrics and live scoring
// every desktop page's header asks who is signed in (js/site-header.ts): a guest, until the account pages below
await p.route("**/api/v1/me", (route) => route.fulfill({ status: 200, contentType: "application/json", body: "null" }));
await p.goto("http://localhost:8099/player.html?mock=1&fakemic=1");
await p.waitForSelector("#player:not([hidden])");
console.log("status:", await p.textContent("#status"));
await p.click("#play");
await p.waitForTimeout(4500);
const t = parseFloat(await p.getAttribute("#roll", "data-time"));
console.log("time after play:", t);
console.log("active line:", await p.textContent(".lyric-line.active"));
const score = parseInt(await p.textContent("#score"), 10);
console.log("live score:", score);
await p.screenshot({ path: process.env.SHOT || "/tmp/shot.png" });
if (!(t > 1)) throw new Error("playhead did not advance");
if (!(await p.$(".lyric-line.active"))) throw new Error("no active lyric");
if (!(score > 30)) throw new Error("fake singer should score well, got " + score);

// Key change: the pitch shifter is a WASM audio worklet made from a blob, which a strict page policy can forbid
await p.click("#key-up");
await p.waitForFunction(() => document.getElementById("key-value").textContent !== "Original key");
await p.waitForTimeout(2500); // the shifter loads on the first change; a refusal shows in #status and the console
const keyStatus = await p.textContent("#status");
console.log("status after key change:", keyStatus);
if (/Key change unavailable|cannot change the key/.test(keyStatus)) throw new Error("key change failed: " + keyStatus);
await p.click("#key-down");
// A shifter the policy stalls never answers (no error, no console message), so ask it for its latency
const latency = await p.evaluate(() => Promise.race([(async () => {
  const { default: SignalsmithStretch } = await import("/vendor/signalsmith-stretch/SignalsmithStretch.mjs");
  const node = await SignalsmithStretch(new AudioContext());
  return node.latency();
})(), new Promise((resolve) => setTimeout(() => resolve(null), 5000))]));
if (latency === null) throw new Error("the key shifter (WASM audio worklet) did not start under the page policy");

// Phone width: same order on screen (roll, lyrics, controls, phone link) and no sideways scroll
await p.setViewportSize({ width: 375, height: 812 });
await p.evaluate(() => { document.getElementById("phone-box").hidden = false; }); // layout only: no phone session here
const tops = await p.evaluate(() => ["roll", "lyrics", "play", "phone-box"].map((id) => document.getElementById(id).getBoundingClientRect().top));
if (tops.some((v, i) => i && v <= tops[i - 1])) throw new Error("phone layout order wrong: " + tops);
const wide = await p.evaluate(() => [...document.querySelectorAll("body *")].filter((e) => e.getBoundingClientRect().right > window.innerWidth + 1 && e.offsetParent).map((e) => e.id || e.tagName));
if (await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)) throw new Error("player scrolls sideways at phone width: " + wide.join(","));
await p.setViewportSize({ width: 1000, height: 760 });

// Every other page loads its modules and renders, against mocked API answers (no backend runs here)
const json = (body) => (route) => route.fulfill({ contentType: "application/json", body: JSON.stringify(body) });
await p.route("**/api/v1/music*", json({ configured: true, total: 1, files: [{ path: "night/tune.mp3", title: "Tune", artist: "Band", duration: 61, lyrics: null, art_from: null }] }));
await p.route("**/api/v1/me", json({ player_id: "p1", name: "Tester" }));
await p.route("**/api/v1/me/passkeys", json({ passkeys: [] }));
await p.route("**/api/v1/me/totp", json({ state: "off" }));
await p.route("**/songs/mock", json({ title: "Tune", artist: "Band", vocal_audio_url: null }));
await p.route("**/api/v1/songs/mock/melody", json({ original: [{ pitch: 60, start: 1, duration: 1 }, { pitch: 64, start: 2, duration: 1 }], edited: null }));

at = "index"; // song entry page renders its form
await p.goto("http://localhost:8099/add.html");
await p.waitForSelector("#song-form #audio");

at = "music";
await p.goto("http://localhost:8099/music.html");
await p.waitForSelector("#music-rows tr");

at = "melody";
await p.goto("http://localhost:8099/melody.html?id=mock");
await p.waitForFunction(() => document.querySelector("#title")?.textContent === "Tune - Band");

at = "account";
await p.goto("http://localhost:8099/account.html");
await p.waitForFunction(() => document.body.textContent.includes("Tester"));

at = "recordings"; // a signed-in player's recordings, each with a player, under the page policy
await p.route("**/api/v1/me/recordings*", json({ recordings: [{ recording_id: "v1", player_id: "p1", song_id: "tune", kind: "video", content_type: "video/webm", size: 4, created_at: 1700000000, offset_ms: 0 }] }));
await p.route("**/api/v1/recordings/v1", (route) => route.fulfill({ status: 204 }));
await p.goto("http://localhost:8099/recordings.html");
await p.waitForSelector("#recording-list li video");
if (!(await p.textContent("#recording-list li")).includes("Video of tune")) throw new Error("recordings page row text wrong");

at = "watch"; // a share link's viewer: one recording, under the page policy, with nothing signed in
const shareToken = "Abc_-0123456789abcdefghijklmnopqrstuvwxyzAB";
await p.route(`**/api/v1/shared/${shareToken}`, json({ kind: "video", content_type: "video/webm", created_at: 1700000000 }));
await p.route(`**/api/v1/shared/${shareToken}/media`, (route) => route.fulfill({ status: 204 }));
await p.goto(`http://localhost:8099/watch.html#${shareToken}`);
await p.waitForSelector("#player video");
if ((await p.$$("#player > *")).length !== 1) throw new Error("the viewer shows more than the one recording");

at = "phone";
await p.goto("http://localhost:8099/phone.html#room=r&token=t");
await p.waitForSelector("#start-box:not([hidden])");

if (errs.length) throw new Error("errors: " + errs.join("|"));
console.log("E2E OK"); await b.close(); srv.close();
