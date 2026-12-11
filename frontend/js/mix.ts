// The player's mixer: the backing track, the guide vocals and the singer's own microphone (the monitor), each with
// its own level, remembered in this browser. With Web Audio each channel is a gain node feeding one bus, where the
// key change's pitch shifter can be put in; without it the media elements' own volume is used and there is no monitor.

import type { KeyValueStorage } from "./types.js";
import { VOICE_BOOST, clampLevel, connectVoice } from "./voice-stage.js";

export type Channel = "music" | "guide" | "monitor";
export type Levels = Record<Channel, number>;

/** The media elements a mixer controls; the guide is absent when the song has no separated vocals. */
export interface MixerElements {
  music?: HTMLMediaElement | null;
  guide?: HTMLMediaElement | null;
}

export interface Mixer {
  canMonitor: boolean;
  canShift: boolean;
  context?: AudioContext;
  setShifter(node: AudioNode | null): void;
  levels(): Levels;
  setLevel(name: Channel, value: number): void;
  /** Add another element to the song's bus (a stem of the stem mixer); returns the setter of its level. */
  addSource(element: HTMLMediaElement, level: number): (level: number) => void;
  attachMic(stream: MediaStream): void;
  detachMic(): void;
  /** The song's sound as a MediaStream (what the speakers get from the bus, without the monitor), made on the first call.
   * Absent without Web Audio. Used to record the performance. */
  tap?(): MediaStream | null;
  resume(): Promise<void>;
}

const KEY = "mixLevels";
const OLD_GUIDE_KEY = "guideVolume"; // the guide slider's level before the mixer
export const LEVELS: Readonly<Levels> = Object.freeze({ music: 1, guide: 0, monitor: 0 });

/** What is heard: the backing alone, the vocals alone, both together (the original mix), or levels set by hand. */
export type MixMode = "backing" | "vocals" | "both" | "custom";

const MODE_LEVELS = {
  backing: { music: 1, guide: 0 },
  vocals: { music: 0, guide: 1 },
  both: { music: 1, guide: 1 },
} as const;

/** The levels for a mode; the microphone monitor is not part of it. */
export function withMixMode(levels: Levels, mode: Exclude<MixMode, "custom">): Levels {
  return { ...levels, ...MODE_LEVELS[mode] };
}

export function mixModeOf(levels: Levels): MixMode {
  for (const mode of ["backing", "vocals", "both"] as const) {
    if (levels.music === MODE_LEVELS[mode].music && levels.guide === MODE_LEVELS[mode].guide) return mode;
  }
  return "custom";
}

const CHANNELS: readonly Channel[] = ["music", "guide", "monitor"];

/** The storage key for a song's levels; without a song, the levels last used for any song. */
const keyFor = (songId?: string): string => (songId ? `${KEY}:${songId}` : KEY);

/** The remembered levels for a song (else the last used), defaults for anything missing or broken. */
export function loadLevels(storage: KeyValueStorage | undefined = globalThis.localStorage, songId?: string): Levels {
  const levels: Levels = { ...LEVELS };
  try {
    const raw = storage?.getItem(keyFor(songId)) ?? storage?.getItem(KEY);
    const saved = JSON.parse(raw ?? "null") as Partial<Record<Channel, unknown>> | null;
    const old = storage?.getItem(OLD_GUIDE_KEY);
    if (saved === null && old !== null && old !== undefined && Number.isFinite(Number(old))) levels.guide = clampLevel(Number(old));
    if (saved && typeof saved === "object") {
      for (const name of CHANNELS) {
        const value = saved[name];
        if (typeof value === "number" && Number.isFinite(value)) levels[name] = clampLevel(value);
      }
    }
  } catch {
    // junk or no storage: defaults
  }
  return levels;
}

export function saveLevels(
  levels: Partial<Levels>,
  storage: KeyValueStorage | undefined = globalThis.localStorage,
  songId?: string,
): void {
  const tidy: Levels = { ...LEVELS };
  for (const name of CHANNELS) tidy[name] = clampLevel(Number(levels[name] ?? LEVELS[name]));
  try {
    storage?.setItem(KEY, JSON.stringify(tidy));
    if (songId) storage?.setItem(keyFor(songId), JSON.stringify(tidy));
  } catch {
    // storage unavailable: the levels last for this page
  }
}

/**
 * Route `elements.music` (and `elements.guide`, when the song has one) through gain nodes on `context`. Media
 * elements can be attached to a context only once, so make one mixer per page. The monitor is the microphone
 * stream played back through the speakers; it is only connected while its level is above zero.
 */
export function createMixer(context: AudioContext, elements: MixerElements, initial: Partial<Levels> = LEVELS): Mixer {
  const levels: Levels = { ...LEVELS, ...initial };
  const gains: Partial<Record<Channel, GainNode>> = {};
  const bus = context.createGain(); // music + guide, before the optional pitch shifter
  bus.connect(context.destination);
  let shifter: AudioNode | null = null;
  let tapNode: MediaStreamAudioDestinationNode | null = null; // the recording's copy of the song, once asked for
  for (const name of ["music", "guide"] as const) {
    const element = elements[name];
    if (!element) continue;
    const gain = context.createGain();
    gain.gain.value = clampLevel(levels[name]);
    context.createMediaElementSource(element).connect(gain).connect(bus);
    gains[name] = gain;
  }
  /** The gain a monitor level means: boosted where the voice stage can limit it. */
  const boost = typeof context.createDynamicsCompressor === "function" ? VOICE_BOOST : 1;
  let monitor: GainNode | null = null; // the end of the voice's stages, made when first heard
  let micSource: MediaStreamAudioSourceNode | null = null;

  const routeMonitor = () => {
    if (!micSource) return;
    micSource.disconnect();
    monitor = null;
    if (levels.monitor <= 0) return;
    monitor = connectVoice(context, micSource, context.destination);
    monitor.gain.value = clampLevel(levels.monitor) * boost;
  };

  return {
    canMonitor: true,
    canShift: true,
    context,
    tap() {
      if (!tapNode) {
        tapNode = context.createMediaStreamDestination();
        (shifter ?? bus).connect(tapNode);
      }
      return tapNode.stream;
    },
    /** Put a node (the key change's pitch shifter) between the song and the speakers, or take it out with null. */
    setShifter(node: AudioNode | null) {
      bus.disconnect();
      if (shifter && shifter !== node) shifter.disconnect();
      shifter = node;
      const last = node ?? bus; // the end of the song's chain: the speakers, and the tap, hear it from here
      if (node) bus.connect(node);
      last.connect(context.destination);
      if (tapNode) last.connect(tapNode);
    },
    levels: () => ({ ...levels }),
    setLevel(name: Channel, value: number) {
      levels[name] = clampLevel(value);
      const gain = gains[name];
      if (name === "monitor") {
        routeMonitor();
      } else if (gain) gain.gain.value = levels[name];
    },
    addSource(element: HTMLMediaElement, level: number) {
      const gain = context.createGain();
      gain.gain.value = clampLevel(level);
      context.createMediaElementSource(element).connect(gain).connect(bus);
      return (next: number) => void (gain.gain.value = clampLevel(next));
    },
    attachMic(stream: MediaStream) {
      micSource?.disconnect();
      micSource = context.createMediaStreamSource(stream);
      routeMonitor();
    },
    detachMic() {
      micSource?.disconnect();
      micSource = null;
    },
    async resume() {
      if (context.state === "suspended") await context.resume();
    },
  };
}

/** The fallback mixer when there is no Web Audio: element volumes, no monitor. */
export function createElementMixer(elements: MixerElements, initial: Partial<Levels> = LEVELS): Mixer {
  const levels: Levels = { ...LEVELS, ...initial };
  const apply = (name: Channel): void => {
    const element = name === "monitor" ? null : elements[name];
    if (element) element.volume = clampLevel(levels[name]);
  };
  apply("music");
  apply("guide");
  return {
    canMonitor: false,
    canShift: false,
    setShifter() {},
    levels: () => ({ ...levels }),
    setLevel(name: Channel, value: number) {
      levels[name] = clampLevel(value);
      apply(name);
    },
    addSource(element: HTMLMediaElement, level: number) {
      const set = (next: number): void => void (element.volume = clampLevel(next));
      set(level);
      return set;
    },
    attachMic() {},
    detachMic() {},
    async resume() {},
  };
}
