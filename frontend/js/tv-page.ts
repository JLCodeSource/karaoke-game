// The TV page (tv.html): the night on a big screen. Wiring only: tv.ts decides, this draws.
import { byId as $ } from "./dom.js";
import { createQueueClient, describeTurn, type Turn } from "./queue.js";
import { installVideoSink, parseReport, tvPlayerUrl } from "./tv-bridge.js";
import { createDirector, headline, remoteUrl, type TvScreen } from "./tv.js";
import { createVideoController, nextVideoMode, parseVideoMode } from "./tv-video.js";

const params = new URLSearchParams(location.search);
const frame = $<HTMLIFrameElement>("tv-frame");
const seconds = params.get("results") === null ? NaN : Number(params.get("results"));

/** Whether the browser lets a page start sound by itself (Chrome says; elsewhere one press is needed). */
const autoplayAllowed = (): boolean => (navigator as { getAutoplayPolicy?: (type: string) => string }).getAutoplayPolicy?.("mediaelement") === "allowed";

let armed = autoplayAllowed();
let waiting: { turn: Turn | null } | null = null; // the turn to play once someone has pressed Start

const VIDEO_KEY = "karaoke.tv.video";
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
      $("tv-video-box").hidden = layout === "hidden";
      $("tv-video-box").dataset["layout"] = layout;
      $("tv-root").dataset["video"] = layout;
    },
  },
  store: {
    read: () => {
      try {
        return localStorage.getItem(VIDEO_KEY);
      } catch {
        return null; // no storage (a private window): the setting is not remembered
      }
    },
    write: (value) => {
      try {
        localStorage.setItem(VIDEO_KEY, value);
      } catch {
        /* as above */
      }
    },
  },
  initial: params.get("video"),
});
videoSelect.value = video.mode();
videoSelect.onchange = () => {
  const mode = parseVideoMode(videoSelect.value);
  if (mode) video.setMode(mode);
};
videoElement.addEventListener("error", () => video.failed());
window.addEventListener("keydown", (event) => {
  if ((event as KeyboardEvent).key !== "v") return;
  video.setMode(nextVideoMode(video.mode()));
  videoSelect.value = video.mode();
});
installVideoSink(window, { show: (stream) => video.show(stream) });

function open(turn: Turn | null): void {
  video.show(null); // a new turn starts without the last singer's video; its own phone sends its own
  frame.src = turn ? tvPlayerUrl(turn, { debug: params.get("debug"), fakemic: params.has("fakemic") }) : "about:blank";
  frame.hidden = turn === null;
}

const screen: TvScreen = {
  show({ now, upcoming, more }) {
    const text = now ? headline(now) : { who: "", song: "" };
    $("tv-who").textContent = text.who;
    $("tv-song").textContent = text.song;
    $("tv-upnext").replaceChildren(
      ...upcoming.map((turn) => {
        const li = document.createElement("li");
        li.textContent = describeTurn(turn);
        return li;
      }),
    );
    $("tv-more").hidden = more === 0;
    $("tv-more").textContent = `and ${more} more`;
  },
  play(turn) {
    $("tv-idle").hidden = turn !== null;
    if (armed) return open(turn);
    waiting = { turn };
    $("tv-start-box").hidden = false;
  },
  score(value, final) {
    $("tv-score-box").hidden = value === null;
    $("tv-score").textContent = value === null ? "" : String(value);
    $("tv-score-label").textContent = final ? "Final score" : "Score";
  },
  problem(text) {
    $("tv-problem").hidden = text === null;
    $("tv-problem").textContent = text ?? "";
  },
};

const director = createDirector({ queue: createQueueClient(), screen, ...(Number.isFinite(seconds) ? { resultsMs: seconds * 1000 } : {}) });

$("tv-start").onclick = () => {
  armed = true;
  $("tv-start-box").hidden = true;
  void $("tv-root").requestFullscreen?.()?.catch(() => {}); // a TV tab looks best full screen; the browser may say no
  if (waiting) open(waiting.turn);
  waiting = null;
};

window.addEventListener("message", (event: MessageEvent) => {
  const report = event.origin === location.origin ? parseReport(event.data) : null;
  if (report) director.report(report);
});

void remoteUrl({ origin: location.origin }).then((url) => {
  $<HTMLAnchorElement>("tv-remote-link").textContent = url;
  $<HTMLAnchorElement>("tv-remote-link").href = url;
});
director.start();
