import { chromium } from "playwright";
import http from "node:http"; import fs from "node:fs"; import path from "node:path";
const root = new URL("..", import.meta.url).pathname;
const types = { ".js": "text/javascript", ".html": "text/html", ".css": "text/css" };
const srv = http.createServer((q, r) => { if (q.url === "/favicon.ico") { r.writeHead(204); r.end(); return; } /* Chrome asks for it; the pages have none */ const f = path.join(root, q.url.split("?")[0]); fs.readFile(f, (e, d) => { if (e) { r.writeHead(404); r.end(); } else { r.writeHead(200, { "content-type": types[path.extname(f)] ?? "application/octet-stream" }); r.end(d); } }); }).listen(8099);
// PLAYWRIGHT_CHANNEL=chrome uses the installed Chrome instead of a downloaded browser (CI, scripts/test-changed.sh)
const b = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL || undefined, args: ["--autoplay-policy=no-user-gesture-required"] });
const p = await b.newPage({ viewport: { width: 1000, height: 760 } });
const errs = []; let at = "player"; // the page being visited, named in every error
p.on("pageerror", (e) => errs.push(`${at}: ${e.message}`)); p.on("console", (m) => m.type() === "error" && errs.push(`${at}: ${m.text()}`));
p.on("response", (r) => r.status() >= 400 && errs.push(`${at}: ${r.status()} ${new URL(r.url()).pathname}`)); // say which file

// Player in mock mode with a pretend singer: playback, lyrics and live scoring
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
await p.goto("http://localhost:8099/index.html");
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

at = "phone";
await p.goto("http://localhost:8099/phone.html#room=r&token=t");
await p.waitForSelector("#start-box:not([hidden])");

if (errs.length) throw new Error("errors: " + errs.join("|"));
console.log("E2E OK"); await b.close(); srv.close();
