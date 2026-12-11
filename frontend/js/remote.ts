// The phone remote for karaoke night (remote.html): what it shows of the queue, and what its buttons do. The page
// (remote-page.ts) draws; this decides. It uses the queue API, and the TV desk (tv-desk.ts) to ask for a mic and leave.

import { describeError } from "./errors.js";
import type { DeskSeat } from "./tv-desk.js";
import { applyLibrary, describeSong, libraryParams, type SongSummary } from "./library.js";
import { describeQueueError, describeSingers, inOrder, mayChange, parseSingers, type QueueClient, type Turn } from "./queue.js";

/** How many songs the search lists at most (a phone screen is small). */
export const RESULT_LIMIT = 30;
/** How long a first tap on Skip waits for the second. */
export const CONFIRM_MS = 3000;

export interface WaitingRow {
  turn: Turn;
  canUp: boolean;
  canDown: boolean;
  /** Earlier/Later/Remove are allowed: this browser queued it, or the viewer is a host. */
  canChange: boolean;
}

export interface NextButton {
  text: string;
  disabled: boolean;
}

export interface RemoteView {
  now: Turn | null;
  waiting: WaitingRow[];
  next: NextButton;
  /** "Join as duet" is on offer on this phone. */
  duet: boolean;
  /** "Take over" is on offer on this phone. */
  takeover: boolean;
  /** Who wants this phone's turn, waiting for a yes or no. */
  asking: string | null;
}

/** One song in the search results. */
export interface SongChoice {
  song_id: string;
  label: string;
  playable: boolean;
  badges: string[];
}

export interface RemoteScreen {
  show(view: RemoteView): void;
  /** The songs found, and the line to show when there are none. */
  results(songs: SongChoice[], empty: string): void;
  /** Good news for the person holding the phone (null clears it). */
  notice(text: string | null): void;
  problem(text: string | null): void;
  /** Skip has been tapped once: the next tap really skips. */
  confirming(on: boolean): void;
  /** This remote has left the TV: take the person back to the app. */
  left(): void;
}

export interface Remote {
  refresh(): Promise<void>;
  start(): () => void;
  search(text: string): Promise<void>;
  add(song: SongChoice, singersText: string, fair: boolean): Promise<void>;
  skip(): Promise<void>;
  /** Join the turn being sung, under the first name typed. */
  join(singersText: string): Promise<void>;
  /** Ask for the turn being sung, for the first name typed. */
  takeOver(singersText: string): Promise<void>;
  /** The queuer's yes or no. */
  answer(accept: boolean): Promise<void>;
  move(entryId: string, by: -1 | 1): Promise<void>;
  remove(entryId: string): Promise<void>;
  /** Ask the TV to show a mic (phone) join code. */
  addMic(): Promise<void>;
  /** Leave the TV: it forgets this remote at once, and the person goes back to the app. */
  disconnect(): Promise<void>;
}

export interface RemoteOptions {
  queue: QueueClient;
  screen: RemoteScreen;
  listSongs: (params: URLSearchParams) => Promise<SongSummary[]>;
  /** This remote's seat at the TV desk. */
  desk?: DeskSeat;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (handle: unknown) => void;
}

/** What the search shows when it finds nothing: with nothing typed, the library itself is empty. */
export function noResults(text: string): string {
  const q = text.trim();
  return q ? `No songs match "${q}".` : "No songs yet. Add songs on the computer, from Add a song or Your music.";
}

export function remoteView(turns: readonly Turn[], host = false): RemoteView {
  const now = turns.find((t) => t.status === "singing") ?? null;
  const waiting = turns.filter((t) => t.status === "waiting");
  const next: NextButton = !waiting.length
    ? now
      ? { text: "Finish this turn", disabled: false }
      : { text: "Nobody is waiting", disabled: true }
    : { text: now ? "Skip to the next turn" : "Start the first turn", disabled: false };
  // not on the phone that queued it: that is its singer's
  const duet = Boolean(now?.duet_seconds) && !now?.mine;
  const takeover = Boolean(now?.takeover_seconds) && !now?.mine;
  const asking = (now?.mine && now.takeover_by) || null;
  return { now, duet, takeover, asking, waiting: waiting.map((turn, i) => ({ turn, canUp: i > 0, canDown: i < waiting.length - 1, canChange: mayChange(turn, host) })), next };
}

export function createRemote({ queue, screen, listSongs, desk, setTimer = (fn, ms) => setTimeout(fn, ms), clearTimer = (h) => clearTimeout(h as ReturnType<typeof setTimeout>) }: RemoteOptions): Remote {
  let view = remoteView([]);
  let confirm: unknown = null; // the pending "tap again to skip"
  let stopLive: (() => void) | null = null; // following the queue's events
  const stopConfirming = (): void => {
    if (confirm === null) return;
    clearTimer(confirm);
    confirm = null;
    screen.confirming(false);
  };
  /** Run a change to the queue: the queue event redraws the lists, so only trouble and good news are said here. */
  const change = async (action: () => Promise<string | null>): Promise<void> => {
    try {
      const notice = await action();
      screen.problem(null);
      if (notice !== null) screen.notice(notice);
    } catch (err) {
      screen.problem(describeQueueError(err));
    }
  };
  let withdraw: unknown = null; // the pending end of a duet offer
  /** The first name typed, saying what is missing when there is none. */
  const typedName = (singersText: string): string | undefined => {
    const [name] = parseSingers(singersText);
    if (!name) screen.problem("Type your name under Add a song first.");
    return name;
  };
  const refresh = async (): Promise<void> => {
    try {
      const snapshot = await queue.list();
      view = remoteView(snapshot.turns, snapshot.host === true);
    } catch (err) {
      screen.problem(describeQueueError(err));
      return;
    }
    screen.problem(null);
    screen.show(view);
    if (withdraw !== null) clearTimer(withdraw);
    // nothing changes the queue when the offer's time runs out, so look again just after
    const left = view.duet || view.takeover ? (view.now?.takeover_seconds ?? view.now?.duet_seconds) : null;
    withdraw = left ? setTimer(() => void refreshInOrder(), (left + 1) * 1000) : null;
  };
  const refreshInOrder = inOrder(refresh);
  return {
    refresh: refreshInOrder,
    start() {
      void refreshInOrder();
      stopLive = queue.subscribe(() => void refreshInOrder());
      return stopLive;
    },
    async search(text) {
      const choice = { q: text, sort: "title" };
      try {
        const songs = applyLibrary(await listSongs(libraryParams(choice)), choice).slice(0, RESULT_LIMIT);
        screen.results(songs.map((song) => ({ song_id: song.song_id, ...describeSong(song) })), noResults(text));
        screen.problem(null);
      } catch (err) {
        screen.problem(describeError(err));
      }
    },
    add: (song, singersText, fair) =>
      change(async () => {
        const singers = parseSingers(singersText);
        await queue.add(song.song_id, singers, { fair });
        return `Added ${song.label} for ${describeSingers(singers)}`;
      }),
    async skip() {
      if (view.next.disabled) return;
      if (view.now && confirm === null) {
        confirm = setTimer(stopConfirming, CONFIRM_MS);
        screen.confirming(true);
        return;
      }
      stopConfirming();
      await change(async () => {
        const turn = await queue.next();
        return turn ? `Next turn: ${turn.title}` : "That was the last turn";
      });
    },
    async takeOver(singersText) {
      const { now, takeover } = view;
      if (!now || !takeover) return;
      const name = typedName(singersText);
      if (!name) return;
      await change(async () => {
        await queue.takeover(now.entry_id, name);
        return "Asked. The phone that queued it decides.";
      });
    },
    async answer(accept) {
      const { now, asking } = view;
      if (!now || !asking) return;
      await change(async () => {
        await queue.answer(now.entry_id, accept);
        return accept ? `${asking} has the turn` : "Kept it";
      });
    },
    async join(singersText) {
      const { now, duet } = view;
      if (!now || !duet) return;
      const name = typedName(singersText);
      if (!name) return;
      await change(async () => {
        await queue.join(now.entry_id, name);
        return `You're in: sing along with ${describeSingers(now.singers)}`;
      });
    },
    move: (entryId, by) => change(async () => (await queue.move(entryId, by), null)),
    remove: (entryId) => change(async () => (await queue.remove(entryId), null)),
    async addMic() {
      if (!desk) return;
      await desk.askMic();
      screen.notice("A mic code is on the TV. Scan it with the phone that will sing.");
    },
    async disconnect() {
      stopLive?.();
      await desk?.leave();
      screen.left();
    },
  };
}
