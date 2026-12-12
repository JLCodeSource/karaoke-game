// The second singer of a turn: their phone's sound, heard by its own pitch detector and scored on their own track.
import { startMic, type MicFrame, type MicHandle } from "./mic.js";
import { createSingerTrack, type SingerTrack } from "./singer-track.js";
import type { Join } from "./phone.js";
import type { Note } from "./types.js";

/** What the page that holds the room hands over for a seat: who sings, their sound and its one-way delay in seconds. */
export interface SingerFeed {
  name: string;
  audio: MediaStream;
  delay: number;
  /** How they joined the turn: a duet voice, to compete, or ("") as the turn named them. */
  join: Join;
}

export interface SecondSinger {
  /** Listen to this singer, or to nobody (null). */
  take(feed: SingerFeed | null): Promise<void>;
  /** The song started over: their score does too. */
  reset(): void;
  /** Their track, null when there is no second singer. */
  track(): SingerTrack | null;
  /** How they joined the turn ("" when they did not say, or there is nobody). */
  join(): Join;
}

export interface SecondSingerOptions {
  /** The calibrated latency every singer is judged with. */
  latency: () => number;
  songTime: () => number;
  playing: () => boolean;
  listen?: (onFrame: (frame: MicFrame) => void, options: { stream: MediaStream }) => Promise<Pick<MicHandle, "windowDelay" | "stop">>;
}

/** The singer being listened to now. */
interface Heard {
  track: SingerTrack;
  audio: MediaStream;
  join: Join;
  stop(): void | Promise<void>;
}

export function createSecondSinger(notes: readonly Note[], { latency, songTime, playing, listen = startMic }: SecondSingerOptions): SecondSinger {
  let heard: Heard | null = null;
  let job = 0; // only the latest hand-over may be listened to: a slow one can be overtaken
  return {
    async take(feed) {
      if (feed && heard && heard.audio === feed.audio) {
        heard.join = feed.join; // the same singer, saying how they joined: nothing else changes
        return;
      }
      const mine = ++job;
      const last = heard;
      heard = null;
      await last?.stop();
      if (!feed || mine !== job) return;
      let delay = feed.delay;
      const entry = { track: createSingerTrack(notes, feed.name, latency()), audio: feed.audio, join: feed.join, stop: (): void | Promise<void> => {} };
      const mic = await listen(({ midi }) => playing() && heard === entry && entry.track.sample(songTime() - delay, midi), { stream: feed.audio });
      if (mine !== job) return void (await mic.stop());
      delay += mic.windowDelay;
      entry.stop = () => mic.stop();
      heard = entry;
    },
    reset() {
      if (heard) heard.track = createSingerTrack(notes, heard.track.name, latency());
    },
    track: () => heard?.track ?? null,
    join: () => heard?.join ?? "",
  };
}
