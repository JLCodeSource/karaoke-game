import { usePlayer } from "../js/party-player.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, memoryStorage, missingIds, reply } from "./helpers.ts";
import { fakeStream } from "./fake-rtc.ts";
import { installTvPage, tvPageIds } from "./tv-page-fake.ts";

const page = installTvPage();
const timers = manualTimers();

const turns = (...list: [string, string, string[], string?][]) => ({ version: 1, turns: list.map(([entry_id, status, singers, artist]) => ({ entry_id, song_id: `s-${entry_id}`, title: `Song ${entry_id}`, artist: artist ?? null, singers, status, has_account: false as boolean })) });
let queue = turns(["a", "singing", ["Ann", "Bob"], "Nobody"], ["b", "waiting", []], ["c", "waiting", ["Cat"]]);
const requests: string[] = [];
/** The queue changes (to `next`, when given): the server's event reaches the TV page, which redraws. */
async function queueChanged(next?: typeof queue): Promise<void> {
  if (next !== undefined) queue = next;
  FakeSource.last.listeners["queue"]?.({ data: "1" });
  await settle();
}

const bodies: Record<string, unknown> = {};
let hostOnTv = true;
let nightEntries = [
  { name: "Ann", total: 130, songs: 2, best_combo: 15, perfects: 7 },
  { name: "Bob", total: 85, songs: 1, best_combo: 10, perfects: 9 },
];
const nightBegan = Date.now() - 3_600_000; // the TV was opened an hour ago: a reload carries on that night
const answer = (url: string, init?: RequestInit): Response => {
    requests.push(`${init?.method ?? "GET"} ${url}`);
    if (init?.body) bodies[url] = JSON.parse(String(init.body)) as unknown;
    if (url === "/api/v1/queue") return reply(queue);
    if (url === "/api/v1/queue/next") return reply({ turn: null });
    if (url === "/api/v1/queue/a/result") return reply({ saved: [{ name: "Ann", player: false }, { name: "Bob", player: false }] }, { status: 201 });
    if (url.startsWith("/api/v1/scoreboard/night?")) return reply({ entries: nightEntries });
    if (url === "/api/v1/songs/s-a/leaderboard?limit=5") return reply({ entries: [{ name: "Bob", score: 91 }] });
    if (url === "/api/v1/me") return reply({ player_id: "p1", name: "Ann", host: hostOnTv }); // a host's session, or Ann's own
    if (url.endsWith("/api/v1/phone/remote")) return reply({ url: "http://192.0.2.20:8080/remote.html", https: false, qr_svg: '<svg viewBox="0 0 33 33"></svg>' });
    return reply({}, { status: 404 });
};
setGlobal("fetch", fetchStub(answer));
class FakeSource {
  static last: FakeSource; // the queue's stream
  static desk: FakeSource; // the TV desk's stream
  listeners: Record<string, (event: { data: string }) => void> = {};
  constructor(url: string) {
    if (url.endsWith("/tv/events")) FakeSource.desk = this;
    else FakeSource.last = this;
  }
  addEventListener(name: string, fn: (event: { data: string }) => void): void {
    this.listeners[name] = fn;
  }
  close(): void {}
}
setGlobal("EventSource", FakeSource);
const windowHandlers: Record<string, ((event: unknown) => void)[]> = {};
const tvWindow: Record<string, unknown> = { addEventListener: (type: string, fn: (event: unknown) => void) => void (windowHandlers[type] ??= []).push(fn) };
setGlobal("window", tvWindow);
const storage = memoryStorage();
setGlobal("localStorage", storage);
setGlobal("sessionStorage", memoryStorage({ "karaoke.tv.night-start": String(nightBegan) }));
setGlobal("location", { search: "?fakemic=1&debug=pitch&results=2&video=background&handover=0", origin: "http://localhost:8080" });
setGlobal("navigator", {}); // no autoplay policy: the browser may refuse sound until someone presses something

await import("../js/tv-page.js");
await settle();
const stage = page.el("tv-stage");
const started: string[] = [];
usePlayer({ start: async (search) => void started.push(search), stop: async () => {} });
/** What the party screen has started: the player's address for it (the song is in the stage, not in a frame). */
const frame = {
  get src() { return started.length ? `player.html${started.at(-1)}` : ""; },
  get hidden() { return stage.hidden; },
};
const say = (data: unknown, origin = "http://localhost:8080") => windowHandlers["message"]?.forEach((fn) => fn({ data, origin }));
const player = (type: string, score: number) => ({ source: "karaoke-player", type, score });

test("the page declares every element the script uses", () => {
  const html = readFileSync(new URL("../player.html", import.meta.url), "utf8");
  assert.deepEqual(missingIds(html, tvPageIds), []);
});

test("the queue is on screen: who sings, the song, and what is up next", () => {
  assert.equal(page.el("tv-who").textContent, "Ann & Bob");
  assert.equal(page.el("tv-song").textContent, "Song a - Nobody");
  assert.deepEqual(page.el("tv-upnext").children.map((li) => li.textContent), ["Anyone - Song b", "Cat - Song c"]);
  assert.equal(page.el("tv-more").hidden, true);
  assert.equal(page.el("tv-idle").hidden, true);
  assert.equal(page.el("tv-now-tag").hidden, false);
  assert.equal(page.el("tv-upnext-empty").hidden, true, "with turns waiting, no 'nobody waiting' line");
});

/** The remote's QR code (the server's 33-module svg) is shown in the element with this id. */
function assertRemoteQr(id: string): void {
  const qr = page.el(id);
  assert.equal(qr.children.length, 1, `${id} holds one code`);
  assert.equal(qr.children[0]?.tagName, "svg");
  assert.equal(qr.children[0]?.attributes["viewBox"], "0 0 33 33");
}

/** The desk tells the TV how many remotes there are and which ask for a mic code is the latest. */
const desk = async (remotes: number, mic: number): Promise<void> => {
  FakeSource.desk.listeners["tv"]?.({ data: JSON.stringify({ remotes, mic }) });
  await settle();
};
const micKeeper = () => tvWindow["karaokeTvPhoneRoom"] as { code(): { show: boolean; fresh: boolean } };

test("the only code the TV shows unprompted is the small one for connecting a remote, with its address", async () => {
  await desk(0, 0);
  assert.equal(page.el("tv-remote-code").hidden, false);
  assert.equal(page.el("tv-remote-link").textContent, "http://192.0.2.20:8080/remote.html");
  assert.equal(page.el("tv-remote-link").href, "http://192.0.2.20:8080/remote.html");
  assertRemoteQr("tv-qr");
  assert.match(page.el("tv-join-status").textContent, /connect a remote/i, "announced for screen readers");
  assert.deepEqual(micKeeper().code(), { show: false, fresh: false });
});

test("the TV offers a phone code for each singer on the turns, and says why when there is no room yet", async () => {
  const select = page.el("tv-code-singer");
  assert.deepEqual(select.options.map((option) => option.value), ["Ann", "Bob", "Cat"]);
  assert.equal(page.el("tv-code-box").hidden, false);
  select.value = "Cat";
  await page.el("tv-code-show").fire("click");
  await settle();
  assert.match(page.el("tv-code-problem").textContent, /Could not make a code for Cat: No phone room yet/);
  assert.equal(page.el("tv-code-problem").hidden, false);
  assert.equal(page.el("tv-code-qr").hidden, true);
});

test("the idle screen and the start screen carry no code", () => {
  const html = readFileSync(new URL("../player.html", import.meta.url), "utf8");
  for (const gone of ["tv-idle-qr", "tv-start-qr", "tv-start-link", "tv-start-note"]) assert.equal(html.includes(`id="${gone}"`), false, gone);
});

test("when a remote connects its code stays for later guests, and the live region says so", async () => {
  await desk(1, 0);
  assert.equal(page.el("tv-remote-code").hidden, false, "#tv-qr is hidden");
  assert.match(page.el("tv-join-status").textContent, /remote connected/i);
});

test("asking for a mic from the remote shows a mic code on the player; a phone joining takes it away", async () => {
  await desk(1, 1);
  assert.deepEqual(micKeeper().code(), { show: true, fresh: true });
  assert.match(page.el("tv-join-status").textContent, /add a mic/i);
  const keeper = tvWindow["karaokeTvPhoneRoom"] as { joined(on: boolean): void };
  keeper.joined(true);
  assert.deepEqual(micKeeper().code(), { show: false, fresh: false });
  assert.match(page.el("tv-join-status").textContent, /mic connected/i);
});

test("when the last remote disconnects, the connect-a-remote code comes back", async () => {
  await desk(0, 1);
  assert.equal(page.el("tv-remote-code").hidden, false);
  assert.match(page.el("tv-join-status").textContent, /remote disconnected/i);
});

test("without https the TV says phones need it for the microphone and camera, and still offers the plain link", () => {
  assert.equal(page.el("tv-remote-note").hidden, false);
  assert.match(page.el("tv-remote-note").textContent, /HTTPS.*microphone and camera/);
});

test("the browser may refuse sound, so one press starts the night, full screen, and then the song plays", async () => {
  assert.equal(page.el("tv-start-box").hidden, false);
  assert.equal(frame.src, "", "nothing plays before the press");
  await page.el("tv-start").fire("click");
  assert.equal(page.el("tv-start-box").hidden, true);
  assert.equal(page.el("tv-root").fullscreenRequests, 1);
  assert.equal(frame.src, "player.html?id=s-a&singer=Ann+%26+Bob&queue=1&debug=pitch&tv=1&fakemic=1");
  assert.equal(frame.hidden, false);
});

test("the player's live score is shown big, then the final score, then the TV moves on after the results", async () => {
  say(player("score", 61));
  assert.equal(page.el("tv-score").textContent, "61");
  assert.equal(page.el("tv-score-label").textContent, "Score");
  assert.equal(page.el("tv-score-box").hidden, false);
  say({ ...player("ended", 74), details: { combo: { best: 6 } } });
  assert.equal(page.el("tv-score").textContent, "74");
  assert.deepEqual(bodies["/api/v1/queue/a/result"], { score: 74, details: { combo: { best: 6 } } }, "the turn's result is kept for its singers");
  assert.equal(page.el("tv-score-label").textContent, "Final score");
  assert.equal(timers.pending[0]?.ms, 2000, "?results=2 sets the pause");
  assert.ok(!requests.includes("POST /api/v1/queue/next"));
  await timers.run();
  assert.ok(requests.includes("POST /api/v1/queue/next"));
});

const rows = (id: string) => page.el(id).children.map((li) => li.children.map((part) => part.textContent));

test("between turns the TV shows the night's ranking since it was opened, and the song's all-time board", async () => {
  await settle(); // the boards' timer went off with the results' one
  assert.ok(requests.includes(`GET /api/v1/scoreboard/night?since=${encodeURIComponent(new Date(nightBegan).toISOString())}`));
  assert.equal(page.el("tv-boards").hidden, false);
  assert.deepEqual(rows("tv-night"), [
    ["Ann", "130", "2 songs · best combo 15 · 7 Perfect"],
    ["Bob", "85", "1 song · best combo 10 · 9 Perfect"],
  ]);
  assert.equal(page.el("tv-night-leaders").textContent, "Best combo: Ann (15) · Most Perfects: Bob (9)");
  assert.equal(page.el("tv-song-board-box").hidden, false);
  assert.equal(page.el("tv-song-board-title").textContent, "All-time: Song a");
  assert.deepEqual(rows("tv-song-board"), [["Bob", "91"]]);
});

test("messages from other pages, or about other things, are ignored", () => {
  say(player("score", 99), "http://evil.test");
  say({ hello: 1 });
  assert.equal(page.el("tv-score").textContent, "74");
});

const sink = () => tvWindow["karaokeTvVideo"] as { show(stream: MediaStream | null): void };
const layout = () => (page.el("tv-video-box").hidden ? "hidden" : page.el("tv-video-box").dataset["layout"]);

test("the singer's video from the phone shows where the setting says, and the setting can be changed", async () => {
  assert.equal(page.el("tv-video-mode").value, "background", "?video=background chooses it");
  assert.equal(layout(), "hidden", "no video, no box");
  const stream = fakeStream(["audio", "video"]);
  sink().show(stream);
  assert.equal(page.el("tv-video").srcObject, stream);
  assert.equal(page.el("tv-video").played, 1);
  assert.equal(layout(), "background");
  page.el("tv-video-mode").value = "box";
  await page.el("tv-video-mode").fire("change");
  assert.equal(layout(), "box");
  assert.equal(storage.getItem("karaoke.tv.video"), "box", "remembered for the next night");
  page.el("tv-video-mode").value = "off";
  await page.el("tv-video-mode").fire("change");
  assert.equal(layout(), "hidden");
  assert.equal(page.el("tv-video").srcObject, null);
  windowHandlers["keydown"]?.forEach((fn) => fn({ key: "v", target: page.el("tv-root") })); // a keyboard on the TV cycles it
  assert.equal(layout(), "box");
  assert.equal(page.el("tv-video-mode").value, "box");
});

test("a video that fails falls back to audio only, and the song carries on", async () => {
  sink().show(fakeStream(["audio", "video"]));
  assert.equal(layout(), "box");
  await page.el("tv-video").fire("error");
  assert.equal(layout(), "hidden");
  assert.equal(frame.hidden, false, "the song is still on");
  sink().show(fakeStream(["audio", "video"]));
  assert.equal(layout(), "box", "the next stream gets a fresh try");
  sink().show(null);
  assert.equal(layout(), "hidden");
});

test("a change in the queue (a phone's skip) puts the next turn on at once", async () => {
  await queueChanged(turns(["b", "singing", []], ["c", "waiting", ["Cat"]]));
  assert.equal(page.el("tv-who").textContent, "Anyone");
  assert.match(frame.src, /^player\.html\?id=s-b&queue=1/);
  assert.equal(page.el("tv-score-box").hidden, true, "the new turn starts without a score");
  assert.equal(page.el("tv-boards").hidden, true, "nor the boards");
  assert.deepEqual(page.el("tv-upnext").children.map((li) => li.textContent), ["Cat - Song c"]);
});

test("the singer's video does not outstay the singer: the next turn starts without it", async () => {
  sink().show(fakeStream(["audio", "video"]));
  assert.equal(layout(), "box");
  await queueChanged(turns(["c", "singing", ["Cat"]]));
  assert.equal(layout(), "hidden");
  assert.equal(page.el("tv-video").srcObject, null);
});

test("the TV keeps one phone room for the night: the room a turn's player hands it is the next turn's", async () => {
  const keeper = tvWindow["karaokeTvPhoneRoom"] as { get(): unknown; set(room: unknown): void } | undefined;
  assert.equal(typeof keeper?.get, "function", "the TV page offers its frame a room keeper");
  assert.equal(keeper?.get(), null, "no room until the first player opens one");
  const room = { room: "r1", playerToken: "tk", joinUrl: "http://192.0.2.20:8080/phone.html#room=r1&token=pt", qrSvg: "<svg/>" };
  keeper?.set(room);
  await queueChanged(turns(["d", "singing", ["Dee"]]));
  assert.match(frame.src, /^player\.html\?id=s-d/);
  assert.deepEqual(keeper?.get(), room);
});

test("a turn with a new singer asks its player to release the last singer's phone, once; the same singer's next turn does not", async () => {
  const keeper = tvWindow["karaokeTvPhoneRoom"] as { handover(): boolean };
  const sing = async (id: string, singers: string[]): Promise<void> => {
    await queueChanged(turns([id, "singing", singers]));
    assert.match(frame.src, new RegExp(`^player\\.html\\?id=s-${id}`));
  };
  keeper.handover(); // whatever the turns before this one left
  await sing("e", ["Dee"]);
  assert.equal(keeper.handover(), false, "Dee again: her phone stays");
  await sing("f", ["Eve"]);
  assert.equal(keeper.handover(), true, "Eve's turn: Dee's phone is let go");
  assert.equal(keeper.handover(), false, "only the first player of the turn releases it");
});

test("an empty queue shows the idle screen with the way to add songs", async () => {
  await queueChanged(turns());
  assert.equal(page.el("tv-idle").hidden, false);
  assert.equal(frame.hidden, true);
  assert.equal(page.el("tv-who").textContent, "");
  assert.equal(page.el("tv-upnext").children.length, 0);
});

test("with nobody singing, the header does not say Now singing, and Up next says nobody is waiting (design audit T4)", async () => {
  await queueChanged(turns());
  assert.equal(page.el("tv-now-tag").hidden, true);
  assert.equal(page.el("tv-upnext-empty").hidden, false);
  assert.equal(page.el("tv-upnext-empty").textContent, "Nobody waiting yet");
});

test("the idle screen shows the night's ranking alone, and no board at all before anyone has sung", async () => {
  await settle();
  assert.equal(page.el("tv-boards").hidden, false);
  assert.equal(page.el("tv-night").children.length, 2);
  assert.equal(page.el("tv-song-board-box").hidden, true);
  nightEntries = [];
  queue = turns(["y", "singing", []]);
  FakeSource.last.listeners["queue"]?.({ data: "1" });
  await settle();
  queue = turns();
  FakeSource.last.listeners["queue"]?.({ data: "1" });
  await settle();
  assert.equal(page.el("tv-boards").hidden, true);
});

test("trouble with the queue is shown", async () => {
  queue = null as unknown as typeof queue;
  setGlobal("fetch", fetchStub(() => reply({}, { status: 503 })));
  await queueChanged();
  assert.equal(page.el("tv-problem").hidden, false);
  assert.match(page.el("tv-problem").textContent, /catalog database/);
});

test("the singer's request to record needs a host on the TV and a turn with an account, is shown on screen and told to the phone, and each turn starts unrecorded", async () => {
  const sink = tvWindow["karaokeTvVideo"] as { record(request: { on: boolean; overlay: boolean }): Promise<string> };
  setGlobal("fetch", fetchStub(answer)); // an earlier test left a server that is down
  const pushed: string[] = [];
  tvWindow["karaokeRecordingState"] = (state: string) => void pushed.push(state); // the player in the stage offers it on this page's window
  assert.equal(page.el("tv-rec").hidden, true, "nothing is recorded unless asked");
  const ownTurn = turns(["k", "singing", ["Kim"]]);
  ownTurn.turns[0]!.has_account = true; // Kim queued it signed in, for themself
  await queueChanged(turns(["g", "singing", ["Gus"]])); // a guest's turn
  assert.equal(await sink.record({ on: true, overlay: false }), "needs-account", "a host on the TV makes it no more anyone's");
  assert.deepEqual(pushed.filter((state) => state !== "off"), ["needs-account"]);
  assert.equal(page.el("tv-rec").hidden, true);
  await queueChanged(ownTurn);
  hostOnTv = false;
  assert.equal(await sink.record({ on: true, overlay: false }), "needs-host", "Kim's turn, but no host vouches for this TV");
  assert.equal(page.el("tv-rec").hidden, true);
  hostOnTv = true;
  assert.equal(await sink.record({ on: true, overlay: true }), "on");
  assert.equal(pushed.at(-1), "on");
  assert.equal(page.el("tv-rec").hidden, false, "the screen says it is recording too");
  assert.match(page.el("tv-rec").textContent, /Recording/);
  await queueChanged(turns(["z", "singing", []]));
  assert.equal(pushed.at(-1), "off", "a new turn: the phone is told it is off again");
  assert.equal(page.el("tv-rec").hidden, true);
});

test("a TV with no host signed in says so at each turn: scores stay off accounts and nothing is filmed", async () => {
  setGlobal("fetch", fetchStub(answer)); // an earlier test may have left a server that is down
  hostOnTv = false;
  await queueChanged(turns(["h1", "singing", ["Hal"]]));
  assert.equal(page.el("tv-no-host").hidden, false);
  assert.match(page.el("tv-no-host").textContent, /No host is signed in on this TV/);
  hostOnTv = true;
  await queueChanged(turns(["h2", "singing", ["Hal"]]));
  assert.equal(page.el("tv-no-host").hidden, true);
});

test("a phone whose media stops is said on screen, and its return for a moment; a new turn starts clean", async () => {
  const keeper = tvWindow["karaokeTvPhoneRoom"] as { health(health: "reconnecting" | "back"): void };
  setGlobal("fetch", fetchStub(answer));
  assert.equal(page.el("tv-link").hidden, true);
  keeper.health("reconnecting");
  assert.equal(page.el("tv-link").hidden, false);
  assert.match(page.el("tv-link").textContent, /Reconnecting to the phone/);
  await timers.run();
  assert.equal(page.el("tv-link").hidden, false, "it stays while the phone is away");
  keeper.health("back");
  assert.match(page.el("tv-link").textContent, /Phone is back/);
  await timers.run();
  assert.equal(page.el("tv-link").hidden, true);
  keeper.health("reconnecting");
  await queueChanged(turns(["y", "singing", ["Yan"]]));
  assert.equal(page.el("tv-link").hidden, true);
});

test("the TV's keyboard works the song: arrows jump 5 s, space plays and pauses", () => {
  const sent: string[] = [];
  let playing = true;
  Object.assign(tvWindow, {
    karaokeControl: ({ id }: { id: string }) => {
      sent.push(id);
      return id !== "pause" || playing; // a paused song takes no pause
    },
  });
  const press = (key: string, target: unknown = page.el("tv-root"), extra: object = {}): void => windowHandlers["keydown"]?.forEach((fn) => fn({ key, target, preventDefault() {}, ...extra }));
  press("ArrowLeft");
  press("ArrowRight");
  press(" ");
  playing = false;
  press(" ");
  assert.deepEqual(sent, ["back5", "forward5", "pause", "pause", "play"]);
  sent.length = 0;
  press("ArrowLeft", page.el("tv-video-mode")); // a picker uses the arrows itself
  press("ArrowLeft", page.el("tv-root"), { ctrlKey: true });
  press(" ", page.el("tv-start")); // space presses a focused button
  assert.deepEqual(sent, []);
});

test("the TV page offers its players a link to the room, holding the call itself", () => {
  const keeper = (window as unknown as { karaokeTvPhoneRoom: { link?: unknown } }).karaokeTvPhoneRoom;
  assert.equal(typeof keeper.link, "function");
});

test("when another phone takes the turn over, the player in the frame is told who sings now; a duet or a new turn is not that", async () => {
  const told: string[] = [];
  tvWindow["karaokeNewSinger"] = (name: string) => (told.push(name), true);
  await queueChanged(turns(["t1", "singing", ["Ann"]]));
  await queueChanged(turns(["t1", "singing", ["Ann", "Bob"]])); // Bob joins the duet: Ann still sings first
  assert.deepEqual(told, []);
  await queueChanged(turns(["t1", "singing", ["Cat"]])); // Cat took the turn over
  assert.deepEqual(told, ["Cat"]);
  await queueChanged(turns(["t2", "singing", ["Dee"]])); // the next turn is its own player's
  assert.deepEqual(told, ["Cat"]);
});

test("the singer's video box moves with the arrow keys, keeps its place, and Reset position puts it back", async () => {
  const area = page.el("tv-main"), box = page.el("tv-video-box");
  const rect = (left: number, top: number, width: number, height: number) => () => ({ left, top, width, height });
  Object.assign(area, { getBoundingClientRect: rect(0, 0, 1600, 900) });
  Object.assign(box, { getBoundingClientRect: rect(32, 18, 320, 240) });
  await box.fire("keydown", { key: "ArrowRight" } as never);
  assert.notEqual(box.style["left"], undefined);
  assert.match(box.style["left"] ?? "", /%$/);
  assert.match(storage.data.get("karaoke.tv.video.place") ?? "", /"x":/);
  await page.el("tv-video-reset").fire("click");
  assert.equal(box.style["left"], "");
  assert.equal(storage.data.has("karaoke.tv.video.place"), false);
});

// The host panel: the controls that need a mouse or a keyboard, out of the sofa's sight until someone at the TV wants them.
const panel = () => page.el("tv-host-panel");
const fromWindow = (type: string, fields: object = {}): void => windowHandlers[type]?.forEach((fn) => fn({ target: page.el("tv-root"), preventDefault() {}, ...fields }));
const idle = async (): Promise<void> => {
  assert.ok(timers.pending.some(({ ms }) => ms === 5000), "the panel is waiting out its 5 s");
  await timers.run();
};

test("the host panel is hidden until the pointer moves, and goes again 5 s later", async () => {
  assert.equal(panel().hidden, true, "#tv-host-panel is showing at the start");
  fromWindow("pointermove");
  assert.equal(panel().hidden, false);
  await idle();
  assert.equal(panel().hidden, true);
});

test("H opens and closes the host panel, Escape closes it, and another key opens it", () => {
  fromWindow("keydown", { key: "h" });
  assert.equal(panel().hidden, false);
  fromWindow("keydown", { key: "H" });
  assert.equal(panel().hidden, true);
  fromWindow("keydown", { key: "Tab" });
  assert.equal(panel().hidden, false);
  fromWindow("keydown", { key: "Escape" });
  assert.equal(panel().hidden, true);
});

test("the song's own keys and a modified key leave the host panel shut; V still changes the video layout", () => {
  const before = page.el("tv-video-mode").value;
  for (const key of [" ", "ArrowLeft", "ArrowRight", "v", "Shift", "Control", "Alt", "Meta"]) fromWindow("keydown", { key });
  fromWindow("keydown", { key: "r", ctrlKey: true });
  assert.equal(panel().hidden, true);
  assert.notEqual(page.el("tv-video-mode").value, before);
});

test("focus inside the host panel holds it open", async () => {
  fromWindow("pointermove");
  await panel().fire("focusin");
  await idle();
  assert.equal(panel().hidden, false);
  await panel().fire("focusout");
  await idle();
  assert.equal(panel().hidden, true);
});
