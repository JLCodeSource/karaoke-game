// What the TV does with the singer's video (tv-page.ts draws it; this decides).

export type VideoMode = "box" | "background" | "off";
export type VideoLayout = VideoMode | "hidden";

export interface VideoView {
  play(stream: MediaStream | null): Promise<void>;
  layout(layout: VideoLayout): void;
}

export interface VideoStore {
  read(): string | null;
  write(value: string): void;
}

export interface VideoController {
  show(stream: MediaStream | null): void;
  setMode(mode: VideoMode): void;
  mode(): VideoMode;
  failed(): void;
}

const STORE_KEY = "karaoke.tv.video";

/** The setting kept in localStorage-like storage; storage that is missing or throws just means it is not remembered. */
export function videoStore(storage: { getItem(key: string): string | null; setItem(key: string, value: string): void } | undefined = globalThis.localStorage): VideoStore {
  return {
    read() {
      try {
        return storage?.getItem(STORE_KEY) ?? null;
      } catch {
        return null;
      }
    },
    write(value) {
      try {
        storage?.setItem(STORE_KEY, value);
      } catch {
        /* not remembered */
      }
    },
  };
}

const MODES: readonly VideoMode[] = ["box", "background", "off"];

/** The mode a word names, or null for anything else. */
export function parseVideoMode(value: string | null | undefined): VideoMode | null {
  return MODES.find((mode) => mode === value) ?? null;
}

/** The mode after this one, for a single key that cycles through them. */
export function nextVideoMode(mode: VideoMode): VideoMode {
  return MODES[(MODES.indexOf(mode) + 1) % MODES.length] ?? "box";
}

/**
 * Follows the stream and the setting: the video is played and laid out when there is a stream, the setting is not
 * "off" and nothing has failed; in every other case the layout is "hidden", the song carries on and only the audio is
 * heard. The setting is the address's word (`initial`), else the last choice (`store`), else a box.
 */
export function createVideoController({ view, store, initial }: { view: VideoView; store: VideoStore; initial: string | null }): VideoController {
  let mode: VideoMode = parseVideoMode(initial) ?? parseVideoMode(store.read()) ?? "box";
  let stream: MediaStream | null = null;
  let broken = false; // the video could not play: audio only until the next stream
  let playing = false;
  const markBroken = (): void => {
    broken = true;
    playing = false;
  };
  const fail = (): void => {
    markBroken();
    view.layout("hidden");
  };
  const sync = (): void => {
    const wanted = stream !== null && mode !== "off" && !broken;
    if (wanted !== playing) {
      playing = wanted;
      const current = stream;
      try {
        view.play(wanted ? current : null).catch(() => stream === current && fail());
      } catch {
        markBroken();
      }
    }
    view.layout(playing ? mode : "hidden");
  };
  return {
    show(next) {
      if (next !== null && next === stream) return; // told again about the stream it has (once per track): leave it be
      if (stream !== null && next !== null) playing = false; // a new stream replaces the one playing
      stream = next;
      broken = false;
      sync();
    },
    setMode(next) {
      mode = next;
      try {
        store.write(next);
      } catch {
        /* the choice is not remembered, the page still follows it */
      }
      sync();
    },
    mode: () => mode,
    failed: fail,
  };
}
