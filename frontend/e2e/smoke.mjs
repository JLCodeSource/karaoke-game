import { chromium } from "playwright";
import http from "node:http"; import fs from "node:fs"; import path from "node:path";
const root = new URL("..", import.meta.url).pathname;
const types = { ".js": "text/javascript", ".html": "text/html", ".css": "text/css" };
const srv = http.createServer((q, r) => { if (q.url === "/favicon.ico") { r.writeHead(204); r.end(); return; } /* Chrome asks for it; the pages have none */ const f = path.join(root, q.url.split("?")[0]); fs.readFile(f, (e, d) => { if (e) { r.writeHead(404); r.end(); } else { r.writeHead(200, { "content-type": types[path.extname(f)] ?? "application/octet-stream" }); r.end(d); } }); }).listen(8099);
// PLAYWRIGHT_CHANNEL=chrome uses the installed Chrome instead of a downloaded browser (CI, scripts/test-changed.sh)
const b = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL || undefined, args: ["--autoplay-policy=no-user-gesture-required"] });
const p = await b.newPage({ viewport: { width: 1000, height: 760 } });
const errs = []; p.on("pageerror", (e) => errs.push(e.message)); p.on("console", (m) => m.type() === "error" && errs.push(m.text()));
p.on("response", (r) => r.status() >= 400 && errs.push(`${r.status()} ${new URL(r.url()).pathname}`)); // say which file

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

// Song entry page renders its form
await p.goto("http://localhost:8099/index.html");
await p.waitForSelector("#song-form #audio");

if (errs.length) throw new Error("errors: " + errs.join("|"));
console.log("E2E OK"); await b.close(); srv.close();
