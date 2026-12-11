// A phone as the microphone, at a phone's screen size, where things go wrong: the TV's player (player.html on the TV's
// screen) opens a room, and phones (phone.html) join it from its QR code. Each test says what the TV shows meanwhile.
import { test, expect, SIGNED_OUT, DEVICES, watch } from "../harness/fixtures.mjs";
import { TV_WAITING, joinPath, openPhoneBox } from "../harness/phone.mjs";
import { held, oneNote } from "../harness/wav.mjs";

const TV = {
  waiting: TV_WAITING,
  connected: "Phone connected.",
  left: "Phone disconnected. Scan again to reconnect.",
  reconnecting: "Reconnecting to the phone...",
};
const PHONE = {
  connected: /^Connected: your voice is going to the player/,
  reconnecting: "Connection lost. Reconnecting...",
  taken: "Another phone is already connected to this player.",
  expired: "This link has expired. Scan the QR code on the player again.",
  released: "Your turn is over: the TV has moved on to the next singer. Thanks for singing!",
};

/** The TV's player on a song (the TUNE, or one pitch with `onePitch`) with its phone box open: the room the server
 * opened, and the join link's path here. */
async function tvWithRoom(open, seed, { allow = [], onePitch = false } = {}) {
  const song = await (onePitch ? seed.song("Harness One Pitch", oneNote()) : seed.song("Harness Test Tune"));
  const tv = await open("tv", { allow: [...SIGNED_OUT, ...allow] });
  const room = await openPhoneBox(tv.page, song);
  return { tv, room, path: joinPath(room.join_url) };
}

/** In a page, before its own scripts: keep each object it makes with the browser class `name` in `window[list]`. */
function keep([name, list]) {
  const Base = window[name];
  window[list] = [];
  window[name] = class extends Base {
    constructor(...args) {
      super(...args);
      window[list].push(this);
    }
  };
}

/** A phone with the join link open, its microphone started from a tap; `init` runs in its pages before theirs. */
async function phoneOn(open, path, { init, allow = [], ...options } = {}) {
  const phone = await open("phone", { ...options, allow: [...SIGNED_OUT, ...allow] });
  if (init) await phone.context.addInitScript(...[init].flat()); // a function, or a function and its argument
  await phone.page.goto(path);
  await phone.page.locator("#start-mic").tap();
  return phone;
}

test("a phone joins from the TV's QR code, and the TV shows it waiting, connected and gone", async ({ open, seed }) => {
  const { tv, room, path } = await tvWithRoom(open, seed);
  // the QR code on the TV is the server's code of the join link, and the link beside it is the same page
  const modules = room.qr_svg.match(/class="qrline"[^>]* d="([^"]+)"/)[1]; // the code's dark modules, as one path
  await expect(tv.page.locator("#phone-qr path.qrline")).toHaveAttribute("d", modules);
  await expect(tv.page.locator("#phone-link")).toHaveText(room.join_url.split("#")[0]);

  const phone = await phoneOn(open, path);
  expect(phone.page.viewportSize()).toEqual(DEVICES.phone.viewport);
  await expect(phone.page.locator("#status")).toHaveText(PHONE.connected);
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.connected);
  // this browser refuses the screen lock: the phone says so, and that its voice still goes to the TV
  await expect(phone.page.locator("#wake-note")).toHaveText(/^Could not keep the screen on \(.+\)\. Your voice is still going to the player/);

  await phone.page.locator("#stop").tap();
  await expect(phone.page.locator("#start-mic"), "a stopped phone can start again").toBeVisible();
  await phone.page.waitForTimeout(1_000); // the stopped socket's close has been reported by now
  await expect(phone.page.locator("#status")).toHaveText("Stopped.");
  await expect(phone.page.locator("#wake-note")).toBeHidden();
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.left);
  await phone.page.locator("#start-mic").tap(); // the same phone starts again: the same room takes it back
  await expect(phone.page.locator("#status")).toHaveText(PHONE.connected);
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.connected);
});

test("a phone browser without the Wake Lock API keeps its screen on with a hidden video", async ({ open, seed }) => {
  const { tv, path } = await tvWithRoom(open, seed);
  const phone = await phoneOn(open, path, { init: () => delete Navigator.prototype.wakeLock }); // as an older phone browser has none
  await expect(phone.page.locator("#status")).toHaveText(PHONE.connected);
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.connected);
  await expect(phone.page.locator("#wake-note")).toHaveText(/^This browser cannot lock the screen, so the page is playing a video you cannot see/);
  await expect.poll(() => phone.page.locator("#wake-video").evaluate((video) => !video.paused && video.currentTime > 0), { message: "the hidden video plays" }).toBe(true);

  await phone.page.locator("#stop").tap();
  await expect.poll(() => phone.page.locator("#wake-video").evaluate((video) => video.paused), { message: "and stops with the microphone" }).toBe(true);
  await expect(phone.page.locator("#wake-note")).toBeHidden();
});

test("a phone whose microphone is refused says so and offers to try again; the TV keeps waiting", async ({ open, seed, playwright, launchOptions, baseURL }) => {
  const { tv, path } = await tvWithRoom(open, seed);
  // a browser whose permission prompt is answered "deny" (the harness's browsers answer "allow")
  const args = launchOptions.args.map((a) => (a === "--use-fake-ui-for-media-stream" ? "--use-fake-ui-for-media-stream=deny" : a));
  const denying = await playwright.chromium.launch({ ...launchOptions, args });
  try {
    const page = await (await denying.newContext({ ...DEVICES.phone, baseURL })).newPage();
    const errors = [];
    watch(page, "phone", errors, SIGNED_OUT);
    await page.goto(path);
    await page.locator("#start-mic").tap();
    await expect(page.locator("#status")).toHaveText("Could not use the microphone: Permission denied");
    await expect(page.locator("#start-mic"), "the singer can allow it and tap again").toBeVisible();
    await expect(page.locator("#stop")).toBeHidden();
    expect(errors).toEqual([]);
  } finally {
    await denying.close();
  }
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.waiting);
});

test("one phone per room: a second is turned away, the first resumes after a reload, and a new turn releases it", async ({ open, seed }) => {
  const { tv, room, path } = await tvWithRoom(open, seed);
  const first = await phoneOn(open, path);
  await expect(first.page.locator("#status")).toHaveText(PHONE.connected);

  // a second phone scans while the first is live: it is turned away, and the first carries on
  const second = await phoneOn(open, path);
  await expect(second.page.locator("#status")).toHaveText(PHONE.taken);
  await expect(first.page.locator("#status")).toHaveText(PHONE.connected);
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.connected);

  // the first phone reloads its page: it shows the room's resume secret, kept for this tab, and is let back in
  expect(await first.page.evaluate((code) => sessionStorage.getItem(`phone-resume:${code}`), room.room)).toBeTruthy();
  await first.page.reload();
  await first.page.locator("#start-mic").tap();
  await expect(first.page.locator("#status")).toHaveText(PHONE.connected);
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.connected);

  // the first phone has stopped: its seat is held for it (PHONE_SEAT_GRACE_SECONDS), so another scan is still turned away
  await first.page.locator("#stop").tap();
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.left);
  await second.page.reload();
  await second.page.locator("#start-mic").tap();
  await expect(second.page.locator("#status")).toHaveText(PHONE.taken);
  await first.page.locator("#start-mic").tap();
  await expect(first.page.locator("#status")).toHaveText(PHONE.connected);
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.connected);

  // the next singer's turn: its player joins the room with release=1, as the TV page's handover does, and the phone is let go
  const joined = await tv.page.evaluate(({ code, token }) => new Promise((done) => {
    const url = new URL(`/api/v1/phone/rooms/${code}/ws`, location.href);
    url.protocol = url.protocol.replace("http", "ws");
    url.search = new URLSearchParams({ role: "player", token, release: "1" }).toString();
    const socket = new WebSocket(url);
    socket.onopen = () => done("open");
    socket.onclose = ({ code }) => done(`closed ${code}`);
  }), { code: room.room, token: room.player_token });
  expect(joined).toBe("open");
  await expect(first.page.locator("#status")).toHaveText(PHONE.released);
  await expect(first.page.locator("#start-mic"), "a released phone does not offer to start again").toBeHidden();
  await second.page.reload(); // the seat is free at once for the new singer
  await second.page.locator("#start-mic").tap();
  // admitted, not turned away; the stand-in player above answers no offer, so it gets no further than connecting
  await expect(second.page.locator("#status")).toHaveText("Connecting to the player...");
});

test("the phone's connection drops: both screens say so, and once the network is back the phone rejoins by itself", async ({ open, seed }) => {
  // a song on one pitch and a phone that holds it: the phone's microphone keeps running through the drop, so the singer
  // is in tune whenever the song starts (with the TUNE, a microphone not restarted just before Play sings it off the beat)
  const { tv, path } = await tvWithRoom(open, seed, { onePitch: true });
  // Playwright's offline mode leaves open sockets and WebRTC alone, so the drop also closes the page's socket to the
  // server, as a lost network does: the page's sockets are kept where the test can reach them
  const phone = await phoneOn(open, path, { init: [keep, ["WebSocket", "openSockets"]], mic: held() });
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.connected);

  await phone.context.setOffline(true);
  await phone.page.evaluate(() => window.openSockets.forEach((socket) => socket.close()));
  await expect(phone.page.locator("#status")).toHaveText(PHONE.reconnecting);
  await expect(phone.page.locator("#stop"), "the singer can still stop while it tries").toBeVisible();
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.left);

  // the network is back: the page rejoins on its own (with the resume secret), with no reload and no tap
  await phone.context.setOffline(false);
  await expect(phone.page.locator("#status")).toHaveText(PHONE.connected, { timeout: 30_000 });
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.connected);

  // the TV plays the song with the phone as its microphone, and the phone's voice (the fake microphone sings the tune) scores
  await tv.page.locator("#play").click();
  await expect(tv.page.locator("#results")).toBeVisible({ timeout: 60_000 });
  expect(parseInt(await tv.page.locator("#final-score").textContent(), 10)).toBeGreaterThan(60);
});

test("the phone's media stops mid-call: both screens say so, a new call is made by itself, and the TV hears the singer", async ({ open, seed }) => {
  const { tv, path } = await tvWithRoom(open, seed, { onePitch: true });
  const phone = await phoneOn(open, path, { init: [keep, ["RTCPeerConnection", "calls"]], mic: held() });
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.connected);

  // the sender goes quiet with the call still "connected", as a frozen phone's does
  // a recovery can be quicker than a look at the screen: keep everything the status says
  await tv.page.locator("#phone-status").evaluate((status) => {
    window.said = [];
    new MutationObserver(() => window.said.push(status.textContent)).observe(status, { childList: true });
  });
  await phone.page.evaluate(() => Promise.all(window.calls.at(-1).getSenders().map((sender) => sender.replaceTrack(null))));
  await expect.poll(() => tv.page.evaluate(() => window.said), { timeout: 30_000 }).toContain(TV.reconnecting);
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.connected, { timeout: 30_000 });
  await expect(phone.page.locator("#status")).toHaveText(PHONE.connected);
  expect(await phone.page.evaluate(() => window.calls.length), "a new call replaced the stopped one").toBeGreaterThan(1);

  await tv.page.locator("#play").click();
  await expect(tv.page.locator("#results")).toBeVisible({ timeout: 60_000 });
  expect(parseInt(await tv.page.locator("#final-score").textContent(), 10)).toBeGreaterThan(60);
});

test("after Disconnect the phone reconnects to its seat without the QR code, from the page or from a new tab", async ({ open, seed }) => {
  const { tv, path } = await tvWithRoom(open, seed);
  const phone = await phoneOn(open, path);
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.connected);

  await phone.page.locator("#disconnect").tap();
  await expect(phone.page.locator("#status")).toHaveText("Disconnected.");
  await expect(phone.page.locator("#home-link a")).toBeVisible();
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.left);
  await expect(phone.page.locator("#start-mic")).toHaveText("Reconnect");
  await phone.page.locator("#start-mic").tap();
  await expect(phone.page.locator("#status")).toHaveText(PHONE.connected);
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.connected);

  // the tab is closed and the page opened again with no code in its address: the phone kept its seat
  const again = await phone.context.newPage();
  await phone.page.close();
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.left);
  await again.goto("/phone.html");
  await again.locator("#start-mic").tap();
  await expect(again.locator("#status")).toHaveText(PHONE.connected);
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.connected);
});

test("an address's rooms are capped: its stalest empty room ends, and too many openings are refused", async ({ open, seed }) => {
  test.setTimeout(5 * 60_000);
  const tooMany = [/^429 POST \/api\/v1\/phone\/rooms$/, /status of 429/];
  const { tv, path } = await tvWithRoom(open, seed, { allow: tooMany });
  const phone = await phoneOn(open, path);
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.connected);
  const openRoom = () => tv.page.evaluate(async () => {
    const res = await fetch("/api/v1/phone/rooms", { method: "POST" });
    return { status: res.status, room: res.ok ? await res.json() : null };
  });

  // an empty room, then 20 more from the same address (PHONE_MAX_ROOMS_PER_ADDRESS): each one past the cap ends the
  // address's stalest empty room; the TV's room, with its phone connected, goes last of all
  const { room: stale } = await openRoom();
  for (let i = 0; i < 20; i++) expect((await openRoom()).status).toBe(201);
  await expect(phone.page.locator("#status")).toHaveText(PHONE.connected);
  await expect(tv.page.locator("#phone-status")).toHaveText(TV.connected);
  const late = await phoneOn(open, joinPath(stale.join_url));
  await expect(late.page.locator("#status")).toHaveText(PHONE.expired); // the room it scanned has ended

  // opening rooms is limited per address (RATE_LIMIT_PHONE_ROOMS a window): past it, the TV's phone button says so
  const useUpTheAllowance = async () => {
    for (let i = 0; i < 100; i++) if ((await openRoom()).status === 429) return Date.now();
    throw new Error("the allowance never ran out");
  };
  await useUpTheAllowance();
  const other = await open("tv", { allow: [...SIGNED_OUT, ...tooMany] });
  await other.page.goto(tv.page.url());
  await expect(other.page.locator("#player")).toBeVisible();
  // the window slides: openings made a minute ago, by earlier tests too, have come back while the page loaded
  const refused = await useUpTheAllowance();
  await other.page.locator("#phone").click();
  await expect(other.page.locator("#status")).toHaveText("Could not open a phone link (429)"); // today: no reason given (bead karaoke-phone-room-limit-message)
  await expect(other.page.locator("#phone"), "the TV can try again").toBeEnabled();

  // every browser of the run shares this address's allowance, so later tests need it whole again: a refused opening
  // is not counted, so a whole window (RATE_LIMIT_WINDOW_SECONDS, 60 s) after the last refusal it is all back
  await tv.page.waitForTimeout(Math.max(0, refused + 61_000 - Date.now()));
  expect((await openRoom()).status).toBe(201);
});
