// The second singer of a turn: their phone's sound, heard by its own pitch detector and scored on their own track.
import { startMic, type MicFrame, type MicHandle } from "./mic.js";
import type { SingerTrack } from "./singer-track.js";
import type { Note } from "./types.js";

/** What the page that holds the room hands over for a seat: who sings, their sound and its one-way delay in seconds. */
export interface SingerFeed {
  name: string;
  audio: MediaStream;
  delay: number;
}

export interface SecondSinger {
  /** Listen to this singer, or to nobody (null). */
  take(feed: SingerFeed | null): Promise<void>;
  /** The song started over: their score does too. */
  reset(): void;
  /** Their track, null when there is no second singer. */
  track(): SingerTrack | null;
}

export interface SecondSingerOptions {
  /** The calibrated latency every singer is judged with. */
  latency: () => number;
  songTime: () => number;
  playing: () => boolean;
  listen?: (onFrame: (frame: MicFrame) => void, options: { stream: MediaStream }) => Promise<Pick<MicHandle, "windowDelay" | "stop">>;
}

export function createSecondSinger(_notes: readonly Note[], { listen = startMic }: SecondSingerOptions): SecondSinger {
  void listen;
  return { take: async () => {}, reset() {}, track: () => null };
}
