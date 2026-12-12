// The singer's camera and the performance video, on the real stack: one turn sung from a phone with Chrome's fake camera.
// The camera is off until the singer turns it on; then it shows on the TV, in its box or dimmed behind the song, from either
// camera, and turning it off leaves the voice and the song going. Recording is the singer's choice: the host's TV makes
// one video of a turn a signed-in singer queued under their own name, keeps it private to that singer's account, and it
// plays with picture and sound. Between turns the TV shows the song's all-time board
// (players only) beside the night's ranking; the next singer's turn lets this phone go. Nothing is recorded of a guest's
// turn, nor on a TV with no host signed in, and the phone says why.
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";
import { expectQr } from "../harness/qr.mjs";
import { held, oneNote } from "../harness/wav.mjs";
import { clearQueue, queueSong } from "../harness/queue.mjs";
import { joinPhone } from "../harness/phone.mjs";

const ROOMS = "/api/v1/phone/rooms";
const TITLE = "Video One Note Long";
// one note, held by the phone's microphone, for 25 s: time to join, film, flip, record and still be singing
const SONG = oneNote(40), IN_TUNE = held();

test("the singer's camera on the TV, and their performance video", async ({ open, seed, playwright, baseURL }) => {
  test.setTimeout(30 * 60_000); // the song through separation on the first run
  await seed.song(TITLE, SONG);

  // --- the host's remote queues the turn: Cat, a guest, with the host, singing under the host's own name
  const remote = await open("remote");
  const host = await seed.host(remote.context);
  await clearQueue(remote.context.request);
  const tv = await open("tv-hd", { allow: SIGNED_OUT });
  // a TV whose browser lets it play sound: no Start the night screen can arrive late and cover what is checked
  await tv.page.addInitScript(() => { navigator.getAutoplayPolicy = () => "allowed"; });
  await seed.host(tv.context); // the night's TV is the host's screen
  const roomsOpened = [];
  tv.page.on("response", (r) => r.request().method() === "POST" && r.url().endsWith(ROOMS) && roomsOpened.push(r));
  await tv.page.goto("/tv.html?video=box&results=120&handover=0");
  await expect(tv.page.locator("#tv-remote-link")).toHaveText(/\/remote\.html$/);
  const remoteUrl = await tv.page.locator("#tv-remote-link").textContent();
  await remote.page.goto(new URL(remoteUrl).pathname);
  await queueSong(remote.page, TITLE, `Cat & ${host.name}`);
  await expect(remote.page.locator("#remote-next")).toHaveText("Start the first turn");
  await remote.page.locator("#remote-next").click();
  if (await tv.page.locator("#tv-start-box").isVisible()) await tv.page.locator("#tv-start").click();

  // --- the song on the TV, without the player's own controls, and the whole join code
  const song = tv.page;
  await expect(song.locator("#roll")).toBeVisible();
  await expect(song.locator("#play"), "the player's controls are hidden on the TV").toBeHidden();
  await expect.poll(() => roomsOpened.length, { message: "the TV opens the night's phone room" }).toBe(1);
  await expect(song.locator("#phone-box"), "no mic code until the remote asks").toBeHidden();
  await remote.page.locator("#remote-add-mic").click();
  await expect.poll(() => roomsOpened.length, { message: "asking for a mic opens a fresh room" }).toBe(2);
  const { join_url: joinUrl } = await roomsOpened[1].json();
  await expect(song.locator("#phone-qr svg")).toBeVisible();
  await expectQr(song.locator("#phone-qr svg"), tv.page.viewportSize(), { minWidth: 160, expected: joinUrl, what: "join code on the TV" });

  // --- the singer's phone joins; its camera is off until asked
  const singer = await open("phone", { allow: SIGNED_OUT, mic: IN_TUNE });
  await joinPhone(singer.page, song, joinUrl);
  await expect(singer.page.locator("#preview"), "the camera is off until the singer turns it on").toBeHidden();
  await expect(tv.page.locator("#tv-video-box")).toBeHidden();
  await expect(singer.page.locator("#record-box"), "recording is offered only with the camera on").toBeHidden();

  const videoOnTv = () => expect.poll(() => tv.page.evaluate(() => {
    const v = document.getElementById("tv-video");
    return !document.getElementById("tv-video-box").hidden && v.videoWidth > 0 && !v.paused;
  }), { message: "the singer's video plays on the TV" }).toBe(true);
  const rollTime = () => song.locator("#roll").evaluate((roll) => Number(roll.dataset.time));

  // --- camera on: in its box on the TV, the player's own preview gives way, the remote's code is still whole
  await singer.page.locator("#camera-toggle").tap();
  await videoOnTv();
  await expect(tv.page.locator("#tv-video-box")).toHaveAttribute("data-layout", "box");
  await expect(song.locator("#phone-video")).toBeHidden();
  // a 720p TV's sidebar fits the screen during a song: the up-next card still shows its first line, whole
  const sidebar = await tv.page.evaluate(() => {
    const card = document.getElementById("tv-upnext").closest(".card").getBoundingClientRect();
    const line = (document.querySelector("#tv-upnext li") ?? document.getElementById("tv-upnext-empty")).getBoundingClientRect();
    return { card: card.bottom, line: line.bottom, join: document.querySelector("aside > .join").getBoundingClientRect().bottom, screen: innerHeight };
  });
  expect(sidebar.line, "the up-next card's first line is cut off").toBeLessThanOrEqual(sidebar.card);
  expect(sidebar.join, "the sidebar runs off the screen").toBeLessThanOrEqual(sidebar.screen);
  await expect(tv.page.locator("#tv-remote-code"), "the code stays for later guests").toBeVisible();

  // --- the back camera, then dimmed behind the song
  await singer.page.locator("#camera-flip").tap();
  await videoOnTv();
  await tv.page.keyboard.press("Tab"); // a key at the TV opens the host panel
  await tv.page.locator("#tv-video-mode").selectOption("background");
  await expect(tv.page.locator("#tv-root")).toHaveAttribute("data-video", "background");
  await videoOnTv();

  // --- camera off: the video goes, the singer is still heard, the song carries on
  const before = await rollTime();
  await singer.page.locator("#camera-toggle").tap();
  await expect(tv.page.locator("#tv-video-box")).toBeHidden();
  await expect.poll(rollTime, { message: "the song carries on" }).toBeGreaterThan(before);
  await expect(singer.page.locator("#status"), "the microphone stays on").toHaveText(/^Connected/);

  // --- recording: off until asked; then the turn, queued by the signed-in host under their own name, is recorded for them
  await singer.page.locator("#camera-toggle").tap();
  await videoOnTv();
  await expect(singer.page.locator("#record-badge")).toBeHidden();
  await expect(tv.page.locator("#tv-rec")).toBeHidden();
  await singer.page.locator("#record-overlay").check();
  await singer.page.locator("#record-toggle").tap();
  await expect(singer.page.locator("#record-badge")).toHaveText(/Recording/);
  await expect(tv.page.locator("#tv-rec")).toBeVisible();
  await tv.page.waitForTimeout(3000); // a few seconds of singing, to the camera
  await expect(tv.page.locator("#tv-score-label")).toHaveText("Final score", { timeout: 40_000 });

  // --- one video of this song, the turn's account's; the phone is back to off
  const videos = async (context) => (await (await context.request.get("/api/v1/me/recordings?kind=video")).json()).recordings;
  await expect.poll(async () => (await videos(remote.context)).length, { message: "the video is uploaded when the song ends", timeout: 15_000 }).toBe(1);
  const [video] = await videos(remote.context);
  expect(video.kind).toBe("video");
  expect(video.content_type).toMatch(/^video\/(webm|mp4)/);
  expect(video.size, "big enough to be a video").toBeGreaterThan(5000);
  await expect(singer.page.locator("#record-badge")).toBeHidden();
  await expect(singer.page.locator("#record-toggle")).toHaveText("Record this performance");

  // --- it plays: 960x540, the length of the take, a picture that is not black, and sound
  const played = await remote.page.evaluate(async (id) => {
    const blob = await (await fetch(`/api/v1/recordings/${id}`)).blob();
    const v = document.createElement("video"); v.muted = false; v.src = URL.createObjectURL(blob);
    const ctx = new AudioContext(), source = ctx.createMediaElementSource(v), analyser = ctx.createAnalyser(); source.connect(analyser);
    await ctx.resume(); await v.play();
    const samples = new Float32Array(analyser.fftSize); let loud = 0; const end = performance.now() + 2500;
    while (performance.now() < end) { analyser.getFloatTimeDomainData(samples); loud = Math.max(loud, Math.sqrt(samples.reduce((a, x) => a + x * x, 0) / samples.length)); await new Promise((r) => setTimeout(r, 50)); }
    const canvas = Object.assign(document.createElement("canvas"), { width: 96, height: 54 }), c = canvas.getContext("2d"); c.drawImage(v, 0, 0, 96, 54);
    const lit = c.getImageData(0, 0, 96, 54).data.reduce((a, x, i) => a + (i % 4 === 3 ? 0 : x), 0);
    v.currentTime = 1e9; await new Promise((r) => (v.onseeked = v.ondurationchange = r)); // a recorder's file has no length until its end is found
    return { w: v.videoWidth, h: v.videoHeight, t: v.currentTime, duration: v.duration, loud, lit };
  }, video.recording_id);
  expect([played.w, played.h], "the video's size").toEqual([960, 540]);
  expect(Math.max(played.duration || 0, played.t), "long enough to be the performance").toBeGreaterThanOrEqual(2);
  expect(played.lit, "the picture is black: the camera is not in it").toBeGreaterThan(5000);
  expect(played.loud, "the video is silent").toBeGreaterThan(0.005);
  // private: nobody signed out gets it back, and another player is told there is no such video
  const stranger = await playwright.request.newContext({ baseURL });
  expect((await stranger.get(`/api/v1/recordings/${video.recording_id}`)).status(), "the video served to someone signed out").toBe(401);
  await seed.account({ request: stranger }, "Stranger"); // seed.account signs up through a context's request
  expect((await stranger.get(`/api/v1/recordings/${video.recording_id}`)).status(), "the video served to another player").toBe(404);
  await stranger.dispose();

  // --- between turns: the song's all-time board lists players only (the host, not Cat), the night's ranking both
  await expect(tv.page.locator("#tv-boards")).toBeVisible({ timeout: 15_000 });
  await expect(tv.page.locator("#tv-song-board-title")).toHaveText(`All-time: ${TITLE}`);
  const songBoard = await tv.page.locator("#tv-song-board li .who").allTextContents();
  expect(songBoard, "the song's board has the signed-in singer").toContain(host.name);
  expect(songBoard, "the song's board lists players only").not.toContain("Cat");
  await expect.poll(async () => (await tv.page.locator("#tv-night li .who").allTextContents()).sort()).toEqual(["Cat", host.name].sort());
  for (const detail of await tv.page.locator("#tv-night li").evaluateAll((lis) => lis.map((li) => li.lastElementChild.textContent))) {
    expect(detail).toMatch(/^1 song · best combo \d+ · \d+ Perfect$/);
  }

  // --- a new singer's turn: the TV lets this phone go (microphone off, told why), in the night's one room
  await queueSong(remote.page, TITLE, "Dee");
  await expect(remote.page.locator("#remote-next")).toBeEnabled();
  await remote.page.locator("#remote-next").click();
  if (await remote.page.locator("#remote-next").textContent() === "Tap again to skip") await remote.page.locator("#remote-next").click();
  await expect(tv.page.locator("#tv-who")).toHaveText("Dee");
  await expect(singer.page.locator("#status")).toHaveText(/next singer/);
  await expect(singer.page.locator("#stop"), "the released phone's microphone is off").toBeHidden();

  // --- Dee's phone joins the same room; nothing is recorded of a guest's turn, nor with no host on the TV, and it says why
  const dee = await open("phone", { allow: SIGNED_OUT, mic: IN_TUNE });
  await joinPhone(dee.page, song, joinUrl);
  await dee.page.locator("#camera-toggle").tap();
  await expect(dee.page.locator("#record-box")).toBeVisible({ timeout: 15_000 });
  const asksToRecord = async (note) => {
    await dee.page.locator("#record-toggle").tap();
    await expect(dee.page.locator("#record-note")).toHaveText(note);
    await expect(dee.page.locator("#record-badge"), "nothing is recorded").toBeHidden();
    await expect(tv.page.locator("#tv-rec")).toBeHidden();
  };
  await asksToRecord(/queue the song yourself, signed in/i);
  expect((await tv.context.request.delete("/api/v1/sessions", { headers: { origin: new URL(baseURL).origin } })).status(), "the host signs out on the TV").toBe(204);
  await asksToRecord(/a host must be signed in on the TV/i);
  expect(roomsOpened, "one phone room for the night, and the one asking for the mic opened").toHaveLength(2);
  await clearQueue(remote.context.request);
});
