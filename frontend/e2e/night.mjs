// A karaoke night in the browser: a phone-sized page (remote.html) drives a TV page (tv.html) through a small fake of
// the game server (the queue API with its event stream, a song library, invented songs with synthesised backing).
// Needs playwright, like smoke.mjs: PLAYWRIGHT_CHANNEL=chrome node e2e/night.mjs
import { chromium } from "playwright";
import http from "node:http";
import fs from "node:fs";
import { expectQr } from "./qr.mjs";
import { serveFile } from "./static.mjs";
import { until } from "./poll.mjs";
import { sineWav } from "./harness/wav.mjs";
const root = new URL("..", import.meta.url).pathname;
const PORT = 8098, ORIGIN = `http://127.0.0.1:${PORT}`;
// what GET /api/v1/phone/remote answers: a real QR code made by the server's own helper (segno, omitsize), of this address
// (karaoke_app/tests/test_phone.py checks the file still is what the server makes)
const REMOTE_URL = "http://192.0.2.20:8098/remote.html";
const REMOTE_QR = fs.readFileSync(new URL("remote-qr.svg", import.meta.url), "utf8");
// what POST /api/v1/phone/rooms answers: the server's QR code of the join link below (test_phone.py checks this file too)
const JOIN_URL = `${ORIGIN}/phone.html#room=r&token=t`;
const JOIN_QR = fs.readFileSync(new URL("phone-qr.svg", import.meta.url), "utf8");

// --- the fake server: the queue the way queue_routes.py keeps it
const library = [["s1", "Tune one", "completed"], ["s2", "Tune two", "completed"], ["s3", "Tune three", "processing"]];
const titleOf = (id) => library.find((s) => s[0] === id)?.[1];
let turns = [], version = 1, ids = 0, roomsOpened = 0; const streams = new Set();
// the recordings store as recordings_routes.py keeps it: private to the owner, who must be signed in
let signedIn = true, recIds = 0; const recordings = new Map();
const ME = { player_id: "p1", name: "Tester", host: true }; // the night's host, signed in on the TV and the remote
// the results the TV saves for each turn, as performances.py keeps them: on the account of the player who joined the turn
// signed in (queue_entries.player_id), and under a guest's name for every other singer
const scored = [];
const joiners = new Map(); // queue entry id -> whether the signed-in player queued it with their own name among its singers
const sung = new Map(); // turns that have been on screen, by id: a turn's result is saved once it is sung
const nightOf = (since) => { // GET /api/v1/scoreboard/night: each singer's total, songs, best combo and Perfects
  const by = new Map();
  for (const { name, score, details } of scored.filter((s) => s.at >= since)) {
    const e = by.get(name) ?? { name, total: 0, songs: 0, best_combo: 0, perfects: 0 };
    e.total += score; e.songs++; e.best_combo = Math.max(e.best_combo, details.combo?.best ?? 0); e.perfects += details.judgements?.perfect ?? 0;
    by.set(name, e);
  }
  return [...by.values()].sort((a, b) => b.total - a.total);
};
const boardOf = (songId) => { const best = new Map(); for (const s of scored) if (s.song_id === songId && s.player) best.set(s.name, Math.max(best.get(s.name) ?? 0, s.score)); return [...best].map(([name, score]) => ({ name, score })).sort((a, b) => b.score - a.score); };
const bump = () => { version++; for (const res of streams) res.write(`event: queue\ndata: ${version}\n\n`); };
const startNext = () => { turns = turns.filter((t) => t.status !== "singing"); const t = turns.find((x) => x.status === "waiting"); if (t) { t.status = "singing"; sung.set(t.entry_id, t); } bump(); return t ?? null; };
// a short invented tune: eight notes from 1 s, with a sine backing that ends at 6.5 s
const notes = [62, 64, 66, 67, 66, 64, 62, 59].map((pitch, i) => ({ pitch, start: 1 + i * 0.6, duration: 0.5 }));
const songJson = (id) => ({ song_id: id, title: titleOf(id), artist: "Nobody", melody_notes: notes, lyrics: notes.map((n, i) => ({ text: `la${i}`, start: n.start, duration: 0.5 })), vocal_audio_url: null });
const LONG_SONG = "s1"; // the recording scenario needs time for the singer to join and agree after the song has begun
const answer = (res, body, status = 200) => { res.writeHead(status, { "content-type": "application/json" }); res.end(body === null ? "" : JSON.stringify(body)); };
const srv = http.createServer((q, res) => {
  const url = new URL(q.url, ORIGIN), p = url.pathname;
  if (p === "/api/v1/recordings" && q.method === "POST") { // binary body: not the JSON path below
    const parts = []; q.on("data", (c) => parts.push(c));
    return q.on("end", () => {
      if (!signedIn) return answer(res, { detail: "Sign in first" }, 401);
      const id = `rec${++recIds}`, query = Object.fromEntries(url.searchParams);
      recordings.set(id, { owner: ME.player_id, type: q.headers["content-type"], bytes: Buffer.concat(parts), query });
      answer(res, { recording_id: id, player_id: ME.player_id, song_id: query.song_id, kind: query.kind, content_type: q.headers["content-type"], size: Buffer.concat(parts).length, created_at: Date.now() / 1000, offset_ms: Number(query.offset_ms) }, 201);
    });
  }
  const turnVideo = p.match(/^\/api\/v1\/queue\/([^/]+)\/recording$/);
  if (turnVideo && q.method === "POST") { // the TV's video of a turn: kept for the turn's account, whoever is signed in on the TV
    const parts = []; q.on("data", (c) => parts.push(c));
    return q.on("end", () => {
      if (!signedIn) return answer(res, { detail: "Sign in as a host" }, 401); // only a host's TV keeps a video
      const t = sung.get(turnVideo[1]);
      if (!t) return answer(res, { detail: "No such turn" }, 404);
      if (!joiners.get(t.entry_id) || [...recordings.values()].some((r) => r.query.entry_id === t.entry_id)) return answer(res, { detail: "This turn keeps no video" }, 409);
      const id = `rec${++recIds}`, query = { kind: "video", song_id: t.song_id, entry_id: t.entry_id, offset_ms: url.searchParams.get("offset_ms") };
      recordings.set(id, { owner: ME.player_id, type: q.headers["content-type"], bytes: Buffer.concat(parts), query });
      answer(res, { saved: true }, 201);
    });
  }
  let raw = ""; q.on("data", (c) => (raw += c)); q.on("end", () => {
    const own = p.match(/^\/api\/v1\/recordings\/([^/]+)$/);
    if (own && q.method === "GET") { const r = signedIn && recordings.get(own[1]); if (!r || r.owner !== ME.player_id) return answer(res, { detail: "Recording not found" }, 404); res.writeHead(200, { "content-type": r.type, "content-length": r.bytes.length }); return res.end(r.bytes); }
    const body = raw ? JSON.parse(raw) : {};
    if (p === "/api/v1/queue/events") { res.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache" }); res.write(`event: queue\ndata: ${version}\n\n`); streams.add(res); return res.on("close", () => streams.delete(res)); }
    if (p === "/api/v1/queue" && q.method === "GET") return answer(res, { version, turns, host: true }); // the e2e runs the night as its host
    if (p === "/api/v1/queue" && q.method === "POST") { const t = { entry_id: `e${++ids}`, song_id: body.song_id, title: titleOf(body.song_id), artist: "Nobody", singers: body.singers, status: "waiting" }; joiners.set(t.entry_id, signedIn && body.singers.some((n) => n.toLowerCase() === ME.name.toLowerCase())); t.has_account = joiners.get(t.entry_id); turns.push(t); bump(); return answer(res, t, 201); }
    const result = p.match(/^\/api\/v1\/queue\/([^/]+)\/result$/);
    if (result) {
      const t = sung.get(result[1]);
      if (!t || t.scored) return answer(res, { detail: "This turn has no result to save" }, t ? 409 : 404);
      t.scored = true;
      const saved = t.singers.map((name) => ({ name, player: joiners.get(t.entry_id) && name.toLowerCase() === ME.name.toLowerCase() }));
      for (const { name, player } of saved) scored.push({ name, player, song_id: t.song_id, score: body.score, details: body.details ?? {}, at: Date.now() });
      return answer(res, { saved }, 201);
    }
    if (p === "/api/v1/queue/next") return answer(res, { turn: startNext() });
    const move = p.match(/^\/api\/v1\/queue\/([^/]+)\/move$/);
    if (move) { const w = turns.filter((t) => t.status === "waiting"), i = w.findIndex((t) => t.entry_id === move[1]), j = i + body.by; if (i < 0 || !w[j]) return answer(res, { detail: "No such waiting turn" }, 404); const a = turns.indexOf(w[i]), b = turns.indexOf(w[j]); [turns[a], turns[b]] = [turns[b], turns[a]]; bump(); return answer(res, null, 204); }
    const del = p.match(/^\/api\/v1\/queue\/([^/]+)$/);
    if (del && q.method === "DELETE") { turns = turns.filter((t) => t.entry_id !== del[1]); bump(); return answer(res, null, 204); }
    if (p === "/api/v1/songs") return answer(res, library.map(([song_id, title, status]) => ({ song_id, title, artist: "Nobody", status, has_lyrics: true })));
    if (p === "/api/v1/phone/remote") return answer(res, { url: REMOTE_URL, https: false, qr_svg: REMOTE_QR });
    if (p === "/api/v1/phone/rooms") return roomsOpened++, answer(res, { room: "r", player_token: "t", join_url: JOIN_URL, qr_svg: JOIN_QR });
    if (p === "/api/v1/me") return signedIn ? answer(res, ME) : answer(res, { detail: "Not signed in" }, 401);
    if (p === "/api/v1/performances") { scored.push({ name: ME.name, player: true, song_id: body.song_id, score: body.score, details: body.details ?? {}, at: Date.now() }); return answer(res, { rank: 1, personal_best: true }, 201); }
    if (p === "/api/v1/scoreboard/night") { const since = Date.parse(url.searchParams.get("since") ?? ""); return Number.isNaN(since) ? answer(res, { detail: "since" }, 422) : answer(res, { entries: nightOf(since) }); }
    const board = p.match(/^\/api\/v1\/songs\/([^/]+)\/leaderboard$/);
    if (board) return answer(res, { entries: boardOf(board[1]) });
    if (/^\/songs\/s\d$/.test(p)) return answer(res, songJson(p.slice(7)));
    if (p.startsWith("/data/accompaniment/")) { res.writeHead(200, { "content-type": "audio/wav" }); return res.end(sineWav(p.endsWith(`/${LONG_SONG}`) ? 16 : 6.5)); }
    if (p.startsWith("/api/")) return answer(res, { detail: "not here" }, 404);
    serveFile(root, p, res);
  });
}).listen(PORT);

const browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL || undefined, args: ["--autoplay-policy=no-user-gesture-required", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] });
const errs = [];
const watch = (page, name) => {
  page.on("pageerror", (e) => errs.push(`${name}: ${e.message}`));
  page.on("console", (m) => m.type() === "error" && !/status of 40[14]/.test(m.text()) && errs.push(`${name}: ${m.text()}`));
  page.on("response", (r) => r.status() >= 400 && !/\/stems$/.test(r.url()) && !(r.status() === 401 && /\/api\/v1\/me$/.test(r.url())) && errs.push(`${name}: ${r.status()} ${new URL(r.url()).pathname}`));
};
const tv = await (await browser.newContext({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 2 })).newPage(); // 2: a QR code is read from sharp pixels
const phone = await (await browser.newContext({ viewport: { width: 375, height: 812 }, hasTouch: true, isMobile: true })).newPage();
watch(tv, "tv"); watch(phone, "remote");
const text = (page, sel) => page.textContent(sel);
/** Fail with `why` when any of these `[page, selector]` is on screen. */
const mustBeHidden = async (why, ...targets) => { for (const [page, sel] of targets) if (await page.isVisible(sel)) throw new Error(why); };
const step = (what) => console.log("-", what);
const seen = { remote: phone, tv }; // the pages to show when a step fails
process.on("uncaughtException", async (e) => { console.error(e.message.split("\n")[0]); console.error("errors so far:", errs); for (const [name, page] of Object.entries(seen)) console.error(`${name}:`, await page.evaluate(() => document.body.innerText).catch(() => "?")); if (seen.tv2) console.error("video:", await seen.tv2.evaluate(() => { const v = document.getElementById("tv-video"); const f = document.getElementById("tv-frame").contentDocument; const pv = f.getElementById("phone-video"); return JSON.stringify({ box: document.getElementById("tv-video-box").hidden, layout: document.getElementById("tv-video-box").dataset.layout, log: window.__log, w: v.videoWidth, paused: v.paused, src: !!v.srcObject, tracks: v.srcObject?.getTracks().map((t) => t.kind + t.readyState), pvHidden: pv.hidden, pvTracks: pv.srcObject?.getTracks().map((t) => t.kind), status: f.getElementById("phone-status").textContent }); }).catch((x) => String(x))); process.exit(1); });

await tv.goto(`${ORIGIN}/tv.html?fakemic=1&results=1`);
await phone.goto(`${ORIGIN}/remote.html`);
step("the TV tells phones where the remote is");
await until(tv, () => document.getElementById("tv-remote-link").textContent.endsWith("/remote.html"));

// A QR code must be whole (inside the screen, square, not cropped), big enough to scan across a room, and a decoder must
// read the remote's address from a screenshot of it.
const checkQr = (page, selector, minWidth, what) => expectQr(page.locator(`${selector} svg`), page.viewportSize(), { minWidth, expected: REMOTE_URL, what });
step("the TV shows the remote as a QR code that scans to its address, with the address and the https note beside it");
await checkQr(tv, "#tv-qr", 150, "tv 1280x720");
if ((await text(tv, "#tv-remote-link")) !== REMOTE_URL) throw new Error("the address under the QR code: " + (await text(tv, "#tv-remote-link")));
if (!/HTTPS.*microphone and camera/.test(await text(tv, "#tv-remote-note")) || !(await tv.isVisible("#tv-remote-note"))) throw new Error("the TV should say phones need HTTPS");
await tv.screenshot({ path: process.env.SHOT_TV_QR || "/tmp/night-tv-qr.png" });
step("the QR code is still whole on a small TV (800x600) and on the Start the night screen");
const tv800 = await (await browser.newContext({ viewport: { width: 800, height: 600 }, deviceScaleFactor: 2 })).newPage();
watch(tv800, "tv800");
await tv800.addInitScript(() => { navigator.getAutoplayPolicy = () => "disallowed"; }); // a browser that wants one press first
await tv800.goto(`${ORIGIN}/tv.html`);
await tv800.waitForSelector("#tv-start-box:not([hidden])");
await until(tv800, () => document.getElementById("tv-start-link").textContent !== "");
await checkQr(tv800, "#tv-start-qr", 200, "start screen 800x600");
if ((await text(tv800, "#tv-start-link")) !== REMOTE_URL) throw new Error("the address on the start screen: " + (await text(tv800, "#tv-start-link")));
await tv800.screenshot({ path: process.env.SHOT_TV_START || "/tmp/night-tv-start.png" });
await tv800.click("#tv-start");
await checkQr(tv800, "#tv-qr", 100, "tv 800x600");
await tv800.context().close();
step("nobody is singing yet: the TV is idle and the remote's big button is off");
await tv.waitForSelector("#tv-idle:not([hidden])");
await phone.waitForSelector("#remote-results li");
if (!(await phone.isDisabled("#remote-next"))) throw new Error("the remote should have nothing to start yet");

// the phone adds three turns; the TV lists them
const add = async (song, singers) => {
  await phone.fill("#remote-singers", singers);
  await phone.click(`#remote-results li:has-text("${song}") button:has-text("Add")`);
  await until(phone, (s) => document.getElementById("remote-notice").textContent.includes(s), song);
};
await add("Tune one", "Ann"); await add("Tune two", "Bob"); await add("Tune one", `Cat & ${ME.name}`);
const upNext = () => tv.$$eval("#tv-upnext li", (lis) => lis.map((li) => li.textContent));
await until(tv, () => document.querySelectorAll("#tv-upnext li").length === 3);
if ((await upNext()).join("|") !== `Ann - Tune one|Bob - Tune two|Cat & ${ME.name} - Tune one`) throw new Error("TV order: " + (await upNext()));
step("a song that is still being prepared cannot be added");
if (await phone.$('#remote-results li:has-text("Tune three") button')) throw new Error("an unready song has an Add button");

step("reorder and remove from the phone");
await phone.click('#remote-queue li:has-text("Cat") button[aria-label^="Earlier"]');
await until(tv, () => document.querySelector("#tv-upnext li:nth-child(2)")?.textContent.startsWith("Cat"));
await phone.click('#remote-queue li:has-text("Cat") button[aria-label^="Remove"]');
await until(tv, () => document.querySelectorAll("#tv-upnext li").length === 2);

step("start the night from the phone: the TV plays Ann's song and scores her");
if ((await text(phone, "#remote-next")) !== "Start the first turn") throw new Error("big button: " + (await text(phone, "#remote-next")));
await phone.click("#remote-next");
if (await tv.isVisible("#tv-start-box")) await tv.click("#tv-start"); // a browser that wants a press first
await until(tv, () => document.getElementById("tv-who").textContent === "Ann");
await until(tv, () => document.getElementById("tv-frame").src.includes("tv=1") && !document.getElementById("tv-frame").hidden);
const frame = tv.frames().find((f) => f.url().includes("player.html"));
await until(frame, () => Number(document.getElementById("roll").dataset.time) > 1.5);
await until(tv, () => Number(document.getElementById("tv-score").textContent) > 20, null, { timeout: 15000 });
if (await tv.isVisible("#tv-frame") === false) throw new Error("the song is not on screen");
if (await frame.isVisible("#play")) throw new Error("the player's controls should be hidden on the TV");
await tv.screenshot({ path: process.env.SHOT_TV || "/tmp/night-tv.png" });

step("the phone skips Ann (two taps): the TV moves to Bob without anyone touching it");
await phone.click("#remote-next");
if ((await text(phone, "#remote-next")) !== "Tap again to skip") throw new Error("skip should ask for a second tap");
await phone.click("#remote-next");
await until(tv, () => document.getElementById("tv-who").textContent === "Bob");
await until(phone, () => document.getElementById("remote-who").textContent === "Bob");

step("Bob's song plays to its end: final score, then the TV goes idle by itself");
await until(tv, () => document.getElementById("tv-score-label").textContent === "Final score", null, { timeout: 30000 });
await tv.waitForSelector("#tv-idle:not([hidden])", { timeout: 15000 });
await until(phone, () => document.getElementById("remote-next").disabled);
step("the idle TV shows the night's ranking: Bob, under his name as a guest, with the score the TV saved for his turn");
await tv.waitForSelector("#tv-boards:not([hidden])", { timeout: 15000 });
const nightRows = () => tv.$$eval("#tv-night li", (lis) => lis.map((li) => [...li.children].map((part) => part.textContent)));
const [[who, total, detail] = []] = await nightRows();
const saved = scored.filter((s) => s.song_id === "s2");
if (saved.length !== 1 || saved[0].name !== "Bob" || saved[0].player) throw new Error("Bob's song saved: " + JSON.stringify(saved));
if (who !== "Bob" || Number(total) !== saved[0].score || !/^1 song · best combo \d+ · \d+ Perfect$/.test(detail)) throw new Error("the night's board: " + JSON.stringify(await nightRows()));
await mustBeHidden("no song's board on the idle screen", [tv, "#tv-song-board-box"]);
await tv.screenshot({ path: process.env.SHOT_TV_BOARD || "/tmp/night-tv-board.png" });

step("the remote is fit for a phone: no sideways scroll, big targets");
if (await phone.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)) throw new Error("the remote scrolls sideways");
await phone.click('#remote-results li:has-text("Tune two") button:has-text("Add")');
await phone.waitForSelector("#remote-queue li button");
const rowHeight = await phone.$eval("#remote-queue li", (li) => li.getBoundingClientRect().height);
if (rowHeight > 70) throw new Error(`a queue row wraps its buttons onto a second line (${Math.round(rowHeight)} px tall)`);
const small = await phone.$$eval("button, input", (els) => els.filter((e) => e.offsetParent && e.type !== "checkbox" && e.getBoundingClientRect().height < 44).map((e) => e.id || e.textContent));
if (small.length) throw new Error("touch targets under 44 px: " + small);
await phone.screenshot({ path: process.env.SHOT_REMOTE || "/tmp/night-remote.png" });

// --- the singer's camera: a phone with Chrome's fake camera, a TV that does not pretend to hear anyone
step("the singer's phone sends its camera: it is off until asked, then shows on the TV, box or behind, and the song carries on");
await tv.close();
const rooms = {}; // the phone room's signalling relay (the real one is karaoke_app/phone_routes.py): role -> socket
const relay = (context) => context.routeWebSocket(/\/api\/v1\/phone\/rooms\/r\/ws/, (ws) => {
  const query = new URL(ws.url()).searchParams, role = query.get("role"), other = () => rooms[role === "phone" ? "player" : "phone"];
  const say = (to, state) => to?.send(JSON.stringify({ type: "peer", state }));
  if (role === "phone" && rooms.phone) return ws.close({ code: 4423 }); // one live phone per room
  if (role === "player" && query.has("release") && rooms.phone) { // a new singer's turn: the last singer's phone goes
    const released = rooms.phone; delete rooms.phone; released.close({ code: 4410 });
  }
  rooms[role] = ws;
  ws.onMessage((m) => other()?.send(m));
  ws.onClose(() => { if (rooms[role] !== ws) return; delete rooms[role]; say(other(), "left"); }); // a replaced socket is no one's
  if (other()) { say(ws, "joined"); say(other(), "joined"); }
});
const singerContext = await browser.newContext({ viewport: { width: 375, height: 812 }, permissions: ["camera", "microphone"] });
await Promise.all([relay(singerContext), relay(phone.context())]);
const tv2 = await (await browser.newContext({ viewport: { width: 1280, height: 720 } })).newPage();
await relay(tv2.context());
watch(tv2, "tv2");
seen.tv2 = tv2;
await tv2.goto(`${ORIGIN}/tv.html?video=box&results=120`);
await until(phone, () => !document.getElementById("remote-next").disabled);
await phone.click("#remote-next");
if (await tv2.isVisible("#tv-start-box")) await tv2.click("#tv-start");
await until(tv2, () => document.getElementById("tv-frame").src.includes("tv=1") && !document.getElementById("tv-frame").hidden);
const song = () => tv2.frames().find((f) => f.url().includes("player.html"));
await until(tv2, () => !!document.getElementById("tv-frame").contentDocument.getElementById("phone-qr")?.innerHTML);
step("the TV shows the whole join code, square and big enough to scan from the sofa, and it reads as the join link");
await expectQr(song().locator("#phone-qr svg"), tv2.viewportSize(), { minWidth: 160, expected: JOIN_URL, what: "join code on the TV" });
const singer = await singerContext.newPage();
watch(singer, "singer");
seen.singer = singer;
await singer.goto(`${ORIGIN}/phone.html#room=r&token=t`);
await singer.click("#start-mic");
await until(singer, () => document.getElementById("status").textContent.startsWith("Connected"), null, { timeout: 15000 });
await until(song(), () => document.getElementById("phone-status").textContent === "Phone connected.");
if (await singer.isVisible("#preview")) throw new Error("the camera should be off until the singer turns it on");
if (await tv2.isVisible("#tv-video-box")) throw new Error("the TV shows video from a phone whose camera is off");
const videoOnTv = () => until(tv2, () => { const v = document.getElementById("tv-video"); return !document.getElementById("tv-video-box").hidden && v.videoWidth > 0 && !v.paused; }, null, { timeout: 15000 });
await tv2.evaluate(() => { const s = window.karaokeTvVideo; const o = s.show; window.__log = []; s.show = (x) => { window.__log.push((x ? "stream" : "null") + " " + new Date().toISOString().slice(17)); o.call(s, x); }; document.getElementById("tv-video").addEventListener("error", () => window.__log.push("error")); });
await singer.click("#camera-toggle");
await videoOnTv();
if (await tv2.getAttribute("#tv-video-box", "data-layout") !== "box") throw new Error("the video should be in its box");
const rollTime = () => song().evaluate(() => Number(document.getElementById("roll").dataset.time));
const before = await rollTime();
await tv2.screenshot({ path: process.env.SHOT_VIDEO || "/tmp/night-video-box.png" });
if (await song().isVisible("#phone-video")) throw new Error("the player's own preview should give way to the TV's");
step("during the song, with the score and the singer's video showing, the remote's code is still whole on the TV");
await checkQr(tv2, "#tv-qr", 150, "tv 1280x720 during a song, video in its box");
step("flip to the back camera, then show it dimmed behind the song");
await singer.click("#camera-flip");
await videoOnTv();
await tv2.selectOption("#tv-video-mode", "background");
await tv2.waitForTimeout(1000); // the first dimmed frame needs a moment to be painted before the screenshot
await until(tv2, () => document.getElementById("tv-root").dataset.video === "background");
await videoOnTv();
await tv2.screenshot({ path: process.env.SHOT_VIDEO_BACK || "/tmp/night-video-background.png" });
step("camera off: the video goes, the singer is still heard, the song carries on");
await singer.click("#camera-toggle");
await until(tv2, () => document.getElementById("tv-video-box").hidden);
await until(song(), (t) => Number(document.getElementById("roll").dataset.time) > t, before);
if ((await singer.textContent("#status")).startsWith("Connected") === false) throw new Error("the microphone dropped when the camera went off");
if (await rollTime() <= before) throw new Error("the song stopped");


// --- the performance on video: the singer asks from the phone, the TV makes one video and keeps it for their account
step("recording is the singer's choice: on a host's TV the turn a signed-in singer queued is recorded, and the video is theirs and plays");
await phone.click("#remote-next"); // skip the turn on screen (two taps)
if ((await text(phone, "#remote-next")) === "Tap again to skip") await phone.click("#remote-next");
await phone.fill("#remote-singers", `Cat & ${ME.name}`); // the same singers as the last turn, so their phone stays; queued from a phone signed in as one of them
await phone.click('#remote-results li:has-text("Tune one") button:has-text("Add")');
await until(phone, () => !document.getElementById("remote-next").disabled);
if ((await text(phone, "#remote-next")).startsWith("Start")) await phone.click("#remote-next");
await until(tv2, (id) => document.getElementById("tv-frame").src.includes(`id=${id}`), LONG_SONG, { timeout: 15000 });
await until(tv2, () => !!document.getElementById("tv-frame").contentDocument.getElementById("phone-qr")?.innerHTML);
await until(song(), () => document.getElementById("phone-status").textContent === "Phone connected.", null, { timeout: 15000 });
step("the singer's phone stayed in the night's one room: the new turn's player joined it, nobody scanned again");
if (roomsOpened !== 1) throw new Error(`the TV opened ${roomsOpened} phone rooms for two turns; one is the night's`);
await mustBeHidden("recording is offered before the camera is on", [singer, "#record-box"]);
await singer.click("#camera-toggle");
await videoOnTv();
await mustBeHidden("recording must be off until the singer asks", [singer, "#record-badge"], [tv2, "#tv-rec"]);
await singer.check("#record-overlay");
await singer.click("#record-toggle");
await singer.waitForSelector("#record-badge:not([hidden])", { timeout: 15000 });
if (!/Recording/.test(await singer.textContent("#record-badge"))) throw new Error("the phone does not say it is recording");
await tv2.waitForSelector("#tv-rec:not([hidden])");
await tv2.waitForTimeout(3000); // a few seconds of singing, to the camera
await tv2.screenshot({ path: process.env.SHOT_RECORDING || "/tmp/night-recording.png" });
await until(tv2, () => document.getElementById("tv-score-label").textContent === "Final score", null, { timeout: 40000 });
const uploaded = async () => { for (let i = 0; i < 60 && recordings.size === 0; i++) await new Promise((r) => setTimeout(r, 250)); return [...recordings.entries()]; };
const [[id, rec] = []] = await uploaded();
if (!rec) throw new Error("the video was not uploaded when the song ended");
if (recordings.size !== 1) throw new Error(`${recordings.size} videos were uploaded`);
if (rec.owner !== ME.player_id) throw new Error("the video is not the singer's");
if (rec.query.kind !== "video" || rec.query.song_id !== "s1" || !rec.query.entry_id) throw new Error("upload query: " + JSON.stringify(rec.query));
if (!/^video\/(webm|mp4)/.test(rec.type) || rec.bytes.length < 5000) throw new Error(`not a video: ${rec.type}, ${rec.bytes.length} bytes`);
await singer.waitForSelector("#record-badge", { state: "hidden" }); // one performance only: the phone is back to off
step("between turns the TV shows the night's ranking and the song's all-time board: Cat as a guest, the signed-in singer on their account");
await tv2.waitForSelector("#tv-boards:not([hidden])", { timeout: 15000 });
if ((await tv2.textContent("#tv-song-board-title")) !== "All-time: Tune one") throw new Error("song board: " + (await tv2.textContent("#tv-song-board-title")));
const songBoardNames = await tv2.$$eval("#tv-song-board li .who", (els) => els.map((e) => e.textContent));
if (songBoardNames.join() !== ME.name) throw new Error("the song's board lists players only, and the one who joined: " + songBoardNames);
const tv2Night = await tv2.$$eval("#tv-night li .who", (els) => els.map((e) => e.textContent).sort());
if (tv2Night.join() !== ["Cat", ME.name].sort().join()) throw new Error("tv2's night began with tv2: Cat's turns' two singers so far, not " + tv2Night);
await tv2.screenshot({ path: process.env.SHOT_TV_BOARDS || "/tmp/night-tv-boards.png" });
if (await singer.textContent("#record-toggle") !== "Record this performance") throw new Error("the phone is not back to off");
const played = await tv2.evaluate(async (recId) => {
  const blob = await (await fetch(`/api/v1/recordings/${recId}`)).blob();
  const v = document.createElement("video"); v.muted = false; v.src = URL.createObjectURL(blob);
  const ctx = new AudioContext(), source = ctx.createMediaElementSource(v), analyser = ctx.createAnalyser(); source.connect(analyser);
  await ctx.resume(); await v.play();
  const samples = new Float32Array(analyser.fftSize); let loud = 0, until = performance.now() + 2500;
  while (performance.now() < until) { analyser.getFloatTimeDomainData(samples); loud = Math.max(loud, Math.sqrt(samples.reduce((a, x) => a + x * x, 0) / samples.length)); await new Promise((r) => setTimeout(r, 50)); }
  const canvas = Object.assign(document.createElement("canvas"), { width: 96, height: 54 }), c = canvas.getContext("2d"); c.drawImage(v, 0, 0, 96, 54);
  const lit = c.getImageData(0, 0, 96, 54).data.reduce((a, x, i) => a + (i % 4 === 3 ? 0 : x), 0);
  v.currentTime = 1e9; await new Promise((r) => (v.onseeked = v.ondurationchange = r)); // a recorder's file has no length until the end is found
  return { w: v.videoWidth, h: v.videoHeight, t: v.currentTime, duration: v.duration, loud, lit, type: blob.type };
}, id);
console.log("  the saved video:", JSON.stringify(played), rec.bytes.length, "bytes");
if (played.w !== 960 || played.h !== 540) throw new Error("size " + played.w + "x" + played.h);
if (!(played.duration >= 2 || played.t >= 2)) throw new Error("too short to be the performance: " + JSON.stringify(played));
if (played.lit < 5000) throw new Error("the picture is black: the camera is not in it");
if (played.loud < 0.005) throw new Error("the video is silent: neither the song nor the voice is in it");
signedIn = false; // private: nobody who is not signed in gets it back
if ((await fetch(`${ORIGIN}/api/v1/recordings/${id}`)).status !== 404) throw new Error("the video was served to a guest"); // asked from here, not a page: its 404 is the answer wanted
signedIn = true;

step("a new singer's turn: the TV lets Cat's phone go (mic off, told why), and Dee's phone scans in to the same room");
await phone.click("#remote-next");
if ((await text(phone, "#remote-next")) === "Tap again to skip") await phone.click("#remote-next");
await phone.fill("#remote-singers", "Dee");
await phone.click('#remote-results li:has-text("Tune two") button:has-text("Add")');
await until(phone, () => !document.getElementById("remote-next").disabled);
if ((await text(phone, "#remote-next")).startsWith("Start")) await phone.click("#remote-next");
await until(tv2, () => document.getElementById("tv-who").textContent === "Dee", null, { timeout: 15000 });
await until(singer, () => /next singer/.test(document.getElementById("status").textContent), null, { timeout: 15000 });
if (await singer.isVisible("#stop")) throw new Error("Cat's phone still offers Stop: its microphone should be off");
await until(tv2, () => !!document.getElementById("tv-frame").contentDocument.getElementById("phone-qr")?.innerHTML);
const deeContext = await browser.newContext({ viewport: { width: 375, height: 812 }, permissions: ["microphone"] });
await relay(deeContext);
const dee = await deeContext.newPage();
watch(dee, "dee");
seen.dee = dee;
await dee.goto(`${ORIGIN}/phone.html#room=r&token=t`);
await dee.click("#start-mic");
await until(dee, () => document.getElementById("status").textContent.startsWith("Connected"), null, { timeout: 15000 });
await until(song(), () => document.getElementById("phone-status").textContent === "Phone connected.", null, { timeout: 15000 });
if (roomsOpened !== 1) throw new Error(`the TV opened ${roomsOpened} phone rooms; one is the night's`);
step("Dee is a guest: a signed-in TV records nothing on that turn, and the phone says why");
await dee.click("#camera-toggle");
await dee.waitForSelector("#record-box:not([hidden])", { timeout: 15000 });
await dee.click("#record-toggle");
await dee.waitForSelector("#record-note:not([hidden])");
if (!/queue the song yourself, signed in/i.test(await dee.textContent("#record-note"))) throw new Error("a guest is not told why nothing is recorded");
await mustBeHidden("a guest's turn must not be recorded", [dee, "#record-badge"], [tv2, "#tv-rec"]);

if (errs.length) throw new Error("errors: " + errs.join("|"));
console.log("NIGHT OK"); await browser.close(); srv.close(); for (const res of streams) res.end();
