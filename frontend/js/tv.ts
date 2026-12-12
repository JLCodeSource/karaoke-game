// The TV's side of karaoke night: what the screen shows of the queue, which turn to play, and when to move on. The page
// (tv-page.ts) draws; this decides. Everything it needs from outside is passed in, so tests drive it by hand.

import type { SecondResult } from "./performances.js";
import type { PlayerReport } from "./tv-bridge.js";
import { describeError } from "./errors.js";
import type { LeaderboardEntry } from "./performances.js";
import type { NightEntry } from "./scoreboard.js";
import { describeQueueError, describeSingers, inOrder, type QueueClient, type Turn } from "./queue.js";

/** How many waiting turns the TV lists; the rest are counted. */
export const UPCOMING_SHOWN = 4;
/** How long the final score stays up before the next turn starts. */
export const RESULTS_MS = 8000;

/** How long after the song ends the boards come up: time for the player to save the result first. */
export const BOARD_MS = 2000;

/** What the TV shows between turns: the night's ranking, and the all-time board of the song just sung (if any). */
export interface Scoreboard {
  night: NightEntry[];
  song: { title: string; entries: LeaderboardEntry[] } | null;
}

/** Where the boards come from: each answers [] when it cannot say, rather than failing. */
export interface ScoreSource {
  night(): Promise<NightEntry[]>;
  song(songId: string): Promise<LeaderboardEntry[]>;
}

export interface TvView {
  now: Turn | null;
  upcoming: Turn[];
  more: number;
}

/** The TV's screen, as the director drives it. */
export const HANDOVER_SECONDS = 10;
export const HANDOVER_READY_SECONDS = 3;

/** What the hand-over between turns says. */
export interface HandoverView {
  who: string;
  title: string;
  artist: string;
  mic: string;
  ready: boolean;
  count: number;
}

export interface TvScreen {
  /** Empty the stage before the headings move on to `next`. */
  clear(next: Turn | null): void;
  /** The hand-over before a turn; null takes it away. */
  handover(view: HandoverView | null): void;
  show(view: TvView): void;
  /** Start this turn in the player, or (null) show the idle screen. */
  play(turn: Turn | null): void;
  /** The live score (final once the song has ended); null clears it. */
  score(value: number | null, final: boolean): void;
  /** Something went wrong (null: it is fine again). */
  problem(text: string | null): void;
  /** The boards between turns; null hides them. */
  scoreboard(board: Scoreboard | null): void;
}

export interface Director {
  /** Show the queue now. */
  refresh(): Promise<void>;
  /** Follow the queue live; returns a function that stops. */
  start(): () => void;
  /** What the player in the frame said. */
  report(report: PlayerReport): void;
  /** How many of the turn's singers have a microphone connected. */
  mics(ready: number): void;
  /** Start the song the hand-over is waiting on. */
  startNow(): void;
  /** Count the hand-over from the top again. */
  restart(): void;
}

export interface DirectorOptions {
  queue: QueueClient;
  screen: TvScreen;
  scores: ScoreSource;
  /** Keep a turn's result for its singers (the server decides whose accounts it reaches). */
  saveResult: (entryId: string, score: number, details: object, second?: SecondResult) => Promise<unknown>;
  resultsMs?: number;
  /** How long the hand-over before a turn waits; 0 starts each turn at once. */
  handoverSeconds?: number;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (handle: unknown) => void;
}

export function tvView(turns: readonly Turn[]): TvView {
  const waiting = turns.filter((t) => t.status === "waiting");
  return {
    now: turns.find((t) => t.status === "singing") ?? null,
    upcoming: waiting.slice(0, UPCOMING_SHOWN),
    more: Math.max(0, waiting.length - UPCOMING_SHOWN),
  };
}

/** "Ann & Bob" and "Title - Artist", for the big lines. */
export function headline(turn: Turn): { who: string; song: string } {
  return { who: describeSingers(turn.singers), song: turn.artist ? `${turn.title} - ${turn.artist}` : turn.title };
}

/** How many microphones a turn can use: one each for up to two singers. */
const microphonesFor = (turn: Turn): number => Math.min(2, Math.max(1, turn.singers?.length ?? 0));

export function handoverView(turn: Turn, ready: number, count: number): HandoverView {
  const names = turn.singers ?? [];
  const who = names.join(" and ");
  const needed = microphonesFor(turn);
  const connected = Math.min(ready, needed);
  const tap = "tap Start microphone on your phone";
  const mic = connected === needed ? "Microphone ready" : connected ? `${connected} of ${needed} microphones ready` : who ? `${who}, ${tap}` : `T${tap.slice(1)}`;
  return { who, title: turn.title, artist: turn.artist ?? "", mic, ready: connected === needed, count };
}

/** The hand-over before a turn: it counts down, hears the microphones, and starts the song at zero. */
function createHandover(screen: Pick<TvScreen, "handover" | "play">, seconds: number, setTimer: (fn: () => void, ms: number) => unknown, clearTimer: (handle: unknown) => void) {
  let handing: { turn: Turn; left: number; timer: unknown } | null = null; // the hand-over on screen
  let ready = 0; // the singers' microphones connected now
  /** Draw it, hurrying it along once every singer's microphone is there. */
  const draw = (): void => {
    if (!handing) return;
    if (ready >= microphonesFor(handing.turn)) handing.left = Math.min(handing.left, HANDOVER_READY_SECONDS);
    screen.handover(handoverView(handing.turn, ready, handing.left));
  };
  const end = (): void => {
    if (!handing) return;
    clearTimer(handing.timer);
    handing = null;
    screen.handover(null);
  };
  const startNow = (): void => {
    if (!handing) return;
    const { turn } = handing;
    end();
    screen.play(turn);
  };
  const tick = (): void => {
    if (!handing) return;
    handing.left -= 1;
    if (handing.left <= 0) return startNow();
    draw();
    handing.timer = setTimer(tick, 1000);
  };
  const begin = (turn: Turn): void => {
    end();
    handing = { turn, left: seconds, timer: undefined };
    draw();
    handing.timer = setTimer(tick, 1000);
  };
  return {
    begin,
    end,
    startNow,
    active: (): boolean => handing !== null,
    /** The same turn, as the queue has it now (someone may have joined it). */
    update(turn: Turn): void {
      if (!handing) return;
      handing.turn = turn;
      draw();
    },
    mics(count: number): void {
      ready = count;
      draw();
    },
    restart(): void {
      if (handing) begin(handing.turn);
    },
  };
}

export function createDirector({ queue, screen, scores, saveResult, handoverSeconds = 0, resultsMs = RESULTS_MS, setTimer = (fn, ms) => setTimeout(fn, ms), clearTimer = (handle) => clearTimeout(handle as ReturnType<typeof setTimeout>) }: DirectorOptions): Director {
  let playing: string | null | undefined; // the turn in the player (null: the idle screen); undefined before the first look
  let current: Turn | null = null;
  let pending: unknown[] = []; // once the song has ended: the boards, and the move to the next turn
  let saving: Promise<unknown> = Promise.resolve(); // the turn's result on its way to the server
  const handover = createHandover(screen, handoverSeconds, setTimer, clearTimer);
  const cancel = (): void => {
    pending.forEach(clearTimer);
    pending = [];
  };
  /** The night's board, with the song's when one was just sung; dropped if the turn has moved on meanwhile. */
  const showBoards = async (sung: Turn | null): Promise<void> => {
    const shownFor = playing;
    await saving;
    const [night, song] = await Promise.all([scores.night(), sung ? scores.song(sung.song_id) : []]);
    if (playing !== shownFor) return;
    screen.scoreboard({ night, song: sung ? { title: sung.title, entries: song } : null });
  };
  const look = async (): Promise<void> => {
    let turns: Turn[];
    try {
      ({ turns } = await queue.list());
    } catch (err) {
      screen.problem(describeQueueError(err));
      return;
    }
    screen.problem(null);
    const view = tvView(turns);
    const id = view.now?.entry_id ?? null;
    const changed = id !== playing;
    // the stage is emptied before the headings move on, so no song shows under another singer's name
    if (changed && handoverSeconds) screen.clear(view.now);
    screen.show(view);
    if (!changed) { // the same turn: leave the song playing, or the hand-over counting
      if (view.now) handover.update(view.now);
      return;
    }
    playing = id;
    current = view.now;
    cancel();
    screen.score(null, false);
    if (current) screen.scoreboard(null);
    else void showBoards(null);
    if (current && handoverSeconds) return handover.begin(current);
    handover.end();
    screen.play(view.now);
  };
  const refresh = inOrder(look);
  return {
    mics: handover.mics,
    startNow: handover.startNow,
    restart: handover.restart,
    refresh,
    start() {
      void refresh();
      return queue.subscribe(() => void refresh());
    },
    report({ type, score, details, second }) {
      if (!playing || handover.active()) return;
      screen.score(score, type === "ended");
      if (type !== "ended" || pending.length > 0) return; // the song ends once a turn
      if (details || second) saving = saveResult(playing, score, details ?? {}, second).catch((err: unknown) => screen.problem(describeError(err)));
      pending = [
        setTimer(() => void queue.next().catch((err: unknown) => screen.problem(describeError(err))), resultsMs), // the queue event moves the screen on
        setTimer(() => void showBoards(current), BOARD_MS),
      ];
    },
  };
}

/** What the TV shows phones: where the remote is, whether that is https, and its QR code (an inline SVG). */
export interface RemoteLink {
  url: string;
  https: boolean;
  qrSvg: string;
}

/** The note the TV shows beside a link that is not https: the browser only lets a page use the microphone and camera over https. */
export const HTTPS_NOTE = "Phones need HTTPS to use the microphone and camera. This link still opens the remote.";

/**
 * Where phones open the remote, from the server: it knows what is really served (the https port only when Caddy
 * runs). If it cannot say, this page's own address is the best there is, with no QR code to draw.
 */
export async function remoteLink({ fetchImpl = (input, init) => fetch(input, init), origin = "" }: { fetchImpl?: typeof fetch; origin?: string } = {}): Promise<RemoteLink> {
  try {
    const res = await fetchImpl(`${origin}/api/v1/phone/remote`);
    if (res.ok) {
      const body = (await res.json()) as { url?: unknown; https?: unknown; qr_svg?: unknown };
      if (typeof body.url === "string" && typeof body.qr_svg === "string") return { url: body.url, https: body.https === true, qrSvg: body.qr_svg };
    }
  } catch {
    /* no network, or the server is older than this page */
  }
  return { url: `${origin}/remote.html`, https: origin.startsWith("https:"), qrSvg: "" };
}

/** What the desk's codes do on the TV: show or hide the "connect a remote" code and the mic code, and say so aloud. */
export interface JoinScreen {
  /** Show a mic code (`fresh`: a new one, not the one already shown), or take it away. */
  micCode(show: boolean, fresh: boolean): void;
  /** A line for the live region (screen readers); the codes appearing and going are announced here. */
  announce(text: string): void;
}

export interface JoinCodes {
  /** The desk's state: how many remotes are connected, and the number of the latest ask for a mic code. */
  desk(state: { remotes: number; mic: number }): void;
  /** A phone joined (or left) as a mic. */
  micJoined(joined: boolean): void;
}

/** How long the host panel stays after the last pointer or key input. */
export const HOST_PANEL_IDLE_MS = 5000;
/** The song's own keys, and the modifiers pressed on their way to a shortcut: none of them asks for the host panel. */
const NOT_FOR_THE_PANEL = new Set([" ", "Enter", "ArrowLeft", "ArrowRight", "v", "V", "Shift", "Control", "Alt", "Meta"]);

export interface HostPanel {
  /** The pointer moved, or a finger or button went down. */
  pointer(): void;
  /** A key with no modifier: H opens and closes, Escape closes, any other that is not the song's opens. */
  key(key: string): void;
  /** Whether focus is inside the panel, which holds it open. */
  focused(inside: boolean): void;
}

/** The host's controls on the party screen: there while someone at the TV is using it, gone otherwise. */
export function createHostPanel(show: (open: boolean) => void): HostPanel {
  let open = false;
  let inside = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const set = (next: boolean): void => {
    clearTimeout(timer);
    open = next;
    if (!open) inside = false; // a hidden element keeps no focus
    show(open);
    if (open) timer = setTimeout(() => set(inside), HOST_PANEL_IDLE_MS);
  };
  return {
    pointer: () => set(true),
    key(key) {
      if (key === "Escape") set(false);
      else if (key === "h" || key === "H") set(!open);
      else if (!NOT_FOR_THE_PANEL.has(key)) set(true);
    },
    focused(value) {
      inside = value;
    },
  };
}

/** The TV's codes follow the desk: the connect-a-remote code is always on the page, a mic code only when asked for. */
export function createJoinCodes(screen: JoinScreen): JoinCodes {
  let remotes: number | null = null; // before the first look the TV knows nothing
  let asked: number | null = null; // the number of the last ask for a mic code the TV has seen
  let wanted = false; // a mic code is showing
  return {
    desk(state) {
      if (state.remotes !== remotes) {
        const first = remotes === null;
        remotes = state.remotes;
        if (remotes === 0) screen.announce(first ? "Scan the code to connect a remote" : "Remote disconnected. Scan the code to connect a remote");
        else screen.announce("Remote connected");
      }
      const before = asked;
      asked = state.mic;
      if (before !== null && state.mic > before) {
        wanted = true;
        screen.micCode(true, true);
        screen.announce("Scan the code to add a mic");
      }
    },
    micJoined(joined) {
      if (!joined || !wanted) return;
      wanted = false;
      screen.micCode(false, false);
      screen.announce("Mic connected");
    },
  };
}
