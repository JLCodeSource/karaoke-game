// The TV page (the party screen: player.html in party mode): the night on a big screen. Wiring only: tv.ts decides, this draws.
import { movablePanel } from "./panel-drag.js";
import { panelStore } from "./panel-layout.js";
import { elementPanelView } from "./panel-view.js";
import { startTurn, stopTurn } from "./party-player.js";
import { isHost } from "./account.js";
import { byId as $, keyIsTaken, say } from "./dom.js";
import { controlMessage, type ControlId } from "./controls.js";
import type { LinkHealth } from "./phone.js";
import { showQr } from "./qr-svg.js";
import { createQueueClient, describeTurn, type Turn } from "./queue.js";
import { backingOf, installRoomKeeper, installVideoSink, parseReport, pushControl, pushNewSinger, pushRecordingState, tvPlayerSearch } from "./tv-bridge.js";
import { createTvRoom } from "./tv-room.js";
import { askForCode, singerNames, type CodeScreen } from "./singer-code.js";
import { insecureNotice, showSecureNotice } from "./secure-context.js";
import { createDirector, createHostPanel, createJoinCodes, HANDOVER_SECONDS, headline, HTTPS_NOTE, remoteLink, type HandoverView, type JoinScreen, type RemoteLink, type Scoreboard, type TvScreen } from "./tv.js";
import { watchDesk } from "./tv-desk.js";
import { createPerformanceKeeper } from "./tv-recording.js";
import { saveTurnResult, songBoard } from "./performances.js";
import { describeLeaders, describeNight, nightBoard, nightStart } from "./scoreboard.js";
import { createVideoController, nextVideoMode, parseVideoMode, videoStore } from "./tv-video.js";
import { sameName } from "./names.js";

const params = new URLSearchParams(location.search);
const stage = $("tv-stage"); // where the song's player runs: in this page (play-start.ts puts the player there)
const seconds = params.get("results") === null ? NaN : Number(params.get("results"));
/** How long the hand-over waits (`?handover=`, in seconds; 0 starts each turn at once). */
const handoverSeconds = params.get("handover") === null ? HANDOVER_SECONDS : Math.max(0, Number(params.get("handover")) || 0);

/** Whether the browser lets a page start sound by itself (Chrome says; elsewhere one press is needed). */
const autoplayAllowed = (): boolean => (navigator as { getAutoplayPolicy?: (type: string) => string }).getAutoplayPolicy?.("mediaelement") === "allowed";

let armed = autoplayAllowed();
let waiting: { turn: Turn | null } | null = null; // the turn to play once someone has pressed Start

/** The video box's height over its width (the style sheet says 4 / 3). */
const VIDEO_SHAPE = 3 / 4;
const videoBox = $("tv-video-box");
const videoElement = $<HTMLVideoElement>("tv-video");
const videoSelect = $<HTMLSelectElement>("tv-video-mode");
/** The singer's video (a phone's camera, sent to the player in the frame): its place, and the setting that chooses it. */
const video = createVideoController({
  view: {
    async play(stream) {
      videoElement.srcObject = stream;
      if (stream) await videoElement.play();
    },
    layout(layout) {
      videoBox.hidden = layout === "hidden";
      videoBox.dataset["layout"] = layout;
      $("tv-root").dataset["video"] = layout;
    },
  },
  store: videoStore(),
  initial: params.get("video"),
});
const showMode = (): void => {
  videoSelect.value = video.mode();
};
showMode();
videoSelect.onchange = () => {
  const mode = parseVideoMode(videoSelect.value);
  if (mode) video.setMode(mode);
};
videoElement.addEventListener("error", () => video.failed());
/** The video box can be dragged, resized from its corner and moved with the arrow keys; where it sits is kept on this device. */
const videoPanel = movablePanel({
  box: videoBox,
  grip: $("tv-video-grip"),
  store: panelStore("karaoke.tv.video.place"),
  view: elementPanelView(videoBox, $("tv-main")),
  shape: VIDEO_SHAPE,
});
$("tv-video-reset").onclick = () => videoPanel.reset();
/** The keys that work the song: a keyboard or a presenter's clicker at the TV. */
const SONG_KEYS: Readonly<Record<string, ControlId>> = { ArrowLeft: "back5", ArrowRight: "forward5" };

const hostPanelBox = $("tv-host-panel");
const hostPanel = createHostPanel((open) => {
  hostPanelBox.hidden = !open;
});
for (const type of ["pointermove", "pointerdown"]) window.addEventListener(type, () => hostPanel.pointer());
hostPanelBox.addEventListener("focusin", () => hostPanel.focused(true));
hostPanelBox.addEventListener("focusout", () => hostPanel.focused(false));

window.addEventListener("keydown", (event) => {
  const { key, altKey, ctrlKey, metaKey } = event as KeyboardEvent;
  if (!altKey && !ctrlKey && !metaKey) hostPanel.key(key);
  if (key === "Enter" && !keyIsTaken(event as KeyboardEvent, /^(select|input|button|a)$/i)) director.startNow();
  if (key === "v") {
    video.setMode(nextVideoMode(video.mode()));
    showMode();
    return;
  }
  const space = key === " ";
  // a picker uses the arrows itself, space presses a button, and with a modifier the keys are the browser's
  const own = space ? /^(select|input|button|a)$/i : /^(select|input)$/i;
  const id = SONG_KEYS[key];
  if ((!space && !id) || keyIsTaken(event as KeyboardEvent, own)) return;
  event.preventDefault();
  const send = (control: ControlId): boolean => pushControl(window, controlMessage(control));
  if (id) send(id);
  else if (!send("pause")) send("play"); // the player says whether pausing changed anything
});

/** The performance on video: only when the singer's phone asks, and only for a turn a signed-in singer queued for
 * themself; the server keeps it for that singer, whoever is signed in on this TV. */
const keeper = createPerformanceKeeper({
  hostOnTv: () => isHost().catch(() => false),
  backing: () => backingOf(window),
  overlay: () => document.getElementById("roll") as HTMLCanvasElement | null, // the player's lyrics and score
  onState: (state) => {
    say("tv-rec", state === "on" ? "\u25CF Recording" : null);
    pushRecordingState(window, state); // the phone shows it too
  },
});
const room = createTvRoom(); // the night's phone room, and the calls with the singers' phones
const rooms = installRoomKeeper(window, room);
installVideoSink(window, {
  show(stream) {
    video.show(stream);
    keeper.singer(stream);
  },
  record: (request) => keeper.request(request),
});

/** How long "Phone is back" stays on screen. */
const BACK_MS = 3000;
let linkNote: ReturnType<typeof setTimeout> | undefined;
/** The phone's media: reconnecting until it is moving again, then back for a moment (null: say nothing). */
function showLink(health: LinkHealth | null): void {
  clearTimeout(linkNote);
  say("tv-link", health === null ? null : health === "reconnecting" ? "Reconnecting to the phone..." : "Phone is back.");
  if (health === "back") linkNote = setTimeout(() => showLink(null), BACK_MS);
}
rooms.onHealth(showLink);

/** A TV with no host signed in still keeps the night's board, as guests, but no account's score or video: say so. */
async function showHostNotice(): Promise<void> {
  const host = await isHost().catch(() => false);
  say("tv-no-host", host ? null : "No host is signed in on this TV: scores count on tonight's board only, not on anyone's account, and nothing is filmed. A host signs in on this TV's account page.");
}

function open(turn: Turn | null): void {
  if (turn) {
    rooms.turn(turn.singers); // a new singer's player lets the last singer's phone go
    void showHostNotice();
  }
  keeper.turn(turn); // and without the last singer's say-so to record
  keeper.singer(null);
  showLink(null);
  video.show(null); // a new turn starts without the last singer's video; its own phone sends its own
  if (turn) void startTurn(tvPlayerSearch(turn, { debug: params.get("debug"), fakemic: params.has("fakemic") }));
  else void stopTurn();
  stage.hidden = turn === null;
}

/** sessionStorage, or none where the browser refuses it: the night then begins with this page. */
const tabStorage = (): Storage | undefined => {
  try {
    return sessionStorage;
  } catch {
    return undefined;
  }
};
const nightBegan = nightStart(tabStorage(), Date.now());

/** One board line, a span per part (its class, its text): who, the number, and for the night what else they did. */
function boardRow(...parts: [kind: string, text: string][]): HTMLLIElement {
  const li = document.createElement("li");
  for (const [kind, text] of parts) {
    const span = document.createElement("span");
    span.className = kind;
    span.textContent = text;
    li.append(span);
  }
  return li;
}

function drawBoards(board: Scoreboard | null): void {
  const song = board?.song?.entries.length ? board.song : null;
  $("tv-boards").hidden = !board || (board.night.length === 0 && !song);
  if (!board) return;
  $("tv-night").replaceChildren(...board.night.map((entry) => boardRow(["who", entry.name], ["total", String(entry.total)], ["detail", describeNight(entry)])));
  $("tv-night-leaders").textContent = describeLeaders(board.night);
  $("tv-song-board-box").hidden = !song;
  $("tv-song-board-title").textContent = song ? `All-time: ${song.title}` : "";
  $("tv-song-board").replaceChildren(...(song?.entries ?? []).map((entry) => boardRow(["who", entry.name ?? ""], ["total", String(entry.score)])));
}

/** Up next: the turns that fit, how many more wait behind them, or that nobody is waiting. */
function drawUpNext(upcoming: readonly Turn[], more: number): void {
  $("tv-upnext").replaceChildren(
    ...upcoming.map((turn) => {
      const li = document.createElement("li");
      li.textContent = describeTurn(turn);
      return li;
    }),
  );
  $("tv-upnext-empty").hidden = upcoming.length > 0;
  $("tv-upnext-empty").textContent = "Nobody waiting yet";
  $("tv-more").hidden = more === 0;
  $("tv-more").textContent = `and ${more} more`;
}

let sung: { entry: string; first: string } | null = null; // the turn on screen and who sings it first

/** A turn another phone took over keeps its entry but has a new first singer: the player restarts its score for them. */
function noteTakeOver(now: Turn | null): void {
  const first = now?.singers?.[0] ?? "";
  if (sung && now && sung.entry === now.entry_id && sung.first && first && !sameName(sung.first, first)) pushNewSinger(window, first);
  sung = now ? { entry: now.entry_id, first } : null;
}

/** Say it to screen readers, in the join card's status line. */
const announce = (text: string): void => void ($("tv-join-status").textContent = text);

const codeSinger = $<HTMLSelectElement>("tv-code-singer");

/** The control for a named singer's phone: whose it can be for, the turns' singers (the picked one stays picked). */
function drawCodePicker(turns: readonly Turn[]): void {
  const names = singerNames(turns);
  const picked = codeSinger.value;
  codeSinger.replaceChildren(
    ...names.map((name) => {
      const option = document.createElement("option");
      option.value = name;
      option.textContent = name;
      return option;
    }),
  );
  if (names.includes(picked)) codeSinger.value = picked;
  $("tv-code-box").hidden = names.length === 0;
}

const codeScreen: CodeScreen = {
  code(code, singer) {
    showQr($("tv-code-qr"), code.qrSvg);
    $("tv-code-qr").setAttribute("aria-label", `QR code that opens the phone for ${singer}`);
    $("tv-code-qr").hidden = false;
    const link = $<HTMLAnchorElement>("tv-code-link");
    link.textContent = code.joinUrl;
    link.href = code.joinUrl;
    link.hidden = false;
    $("tv-code-problem").hidden = true;
    announce(`A code for ${singer}'s phone is on the screen.`);
  },
  problem(text) {
    $("tv-code-qr").hidden = true;
    $("tv-code-link").hidden = true;
    say("tv-code-problem", text);
  },
};
$("tv-code-show").onclick = () => void askForCode(codeSinger.value, room.joinCode, codeScreen);

let onStage = false; // the queue has a turn being sung
/** "Now singing" belongs to a turn whose hand-over is over. */
const drawNowTag = (): void => {
  $("tv-now-tag").hidden = !onStage || !$("tv-handover").hidden;
};
let micsReady = 0; // the turn's singers with a microphone connected
let remoteQr = ""; // the remote's code, shown again on the hand-over for a singer with no remote open

function drawHandover(view: HandoverView | null): void {
  $("tv-handover").hidden = view === null;
  showQr($("tv-handover-qr"), view && !view.ready ? remoteQr : "");
  if (!view) return;
  const write = (id: string, text: string): void => {
    if ($(id).textContent !== text) $(id).textContent = text; // an unchanged line is not read aloud again
  };
  write("tv-handover-who", view.who);
  write("tv-handover-title", view.title);
  write("tv-handover-artist", view.artist);
  write("tv-handover-mic-text", view.mic);
  write("tv-handover-count", `Starting in ${view.count}`);
  $("tv-handover-dot").hidden = !view.ready;
}

const screen: TvScreen = {
  clear(next) {
    if (next && rooms.next(next.singers)) room.release(); // before the hand-over, so the next singer's phone stays
    open(null);
    say("tv-no-mic", null);
    $("tv-idle").hidden = true;
    drawBoards(null);
  },
  handover(view) {
    drawHandover(view);
    drawNowTag();
    if (view && !armed) $("tv-start-box").hidden = false;
  },
  show({ now, upcoming, more }) {
    room.singers(now?.singers ?? []); // a duet may be joined mid-song
    noteTakeOver(now);
    drawCodePicker(now ? [now, ...upcoming] : upcoming);
    const text = now ? headline(now) : { who: "", song: "" };
    onStage = now !== null;
    drawNowTag();
    $("tv-who").textContent = text.who;
    $("tv-song").textContent = text.song;
    drawUpNext(upcoming, more);
  },
  play(turn) {
    $("tv-idle").hidden = turn !== null;
    if (turn && handoverSeconds && !micsReady) say("tv-no-mic", "No microphone yet: tap Start microphone on your phone");
    if (armed) return open(turn);
    waiting = { turn };
    $("tv-start-box").hidden = false;
  },
  score(value, final) {
    $("tv-score-box").hidden = value === null;
    $("tv-score").textContent = value === null ? "" : String(value);
    $("tv-score-label").textContent = final ? "Final score" : "Score";
  },
  scoreboard: drawBoards,
  problem(text) {
    say("tv-problem", text);
  },
};

const director = createDirector({ handoverSeconds, queue: createQueueClient(), screen, scores: { night: () => nightBoard(nightBegan), song: (songId) => songBoard(songId).catch(() => []) }, saveResult: (entryId, score, details, second) => saveTurnResult(entryId, score, details, { second }), ...(Number.isFinite(seconds) ? { resultsMs: seconds * 1000 } : {}) });

$("tv-start").onclick = () => {
  armed = true;
  hostPanel.key("Escape"); // that press was to start the night, not to ask for the panel
  $("tv-start-box").hidden = true;
  void $("tv-root").requestFullscreen?.()?.catch(() => {}); // a TV tab looks best full screen; the browser may say no
  if (waiting) open(waiting.turn);
  else director.restart(); // nobody has seen the hand-over yet: count it from the top
  waiting = null;
};
room.onMics((ready) => {
  micsReady = ready;
  if (ready) say("tv-no-mic", null);
  director.mics(ready);
});

window.addEventListener("message", (event: MessageEvent) => {
  const report = event.origin === location.origin ? parseReport(event.data) : null;
  if (!report) return;
  director.report(report);
  if (report.type === "score") void keeper.playing();
  else void keeper.ended();
});

/** The remote's address, QR code and (when it is not https) the note. */
function showRemote(link: RemoteLink): void {
  remoteQr = link.qrSvg;
  showQr($("tv-qr"), link.qrSvg);
  const address = $<HTMLAnchorElement>("tv-remote-link");
  address.textContent = link.url;
  address.href = link.url;
  say("tv-remote-note", link.https ? null : HTTPS_NOTE);
  showSecureNotice("tv-secure-note", "tv-secure-switch", insecureNotice(window.isSecureContext, location.href, link));
}

/** The mic code the TV shows when asked for, on the player; the remote's own code is on the join card all the time. */
const joinScreen: JoinScreen = {
  micCode: (show, fresh) => rooms.code(show, fresh),
  announce,
};
const joinCodes = createJoinCodes(joinScreen);
rooms.onJoined((joined) => joinCodes.micJoined(joined));
watchDesk((state) => joinCodes.desk(state));
void remoteLink({ origin: location.origin }).then(showRemote);
director.start();
