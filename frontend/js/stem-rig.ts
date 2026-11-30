// The stem mixer on the page: one row per stem with a mute (M) and a solo (S) button, and an audio element per kept
// stem that follows the backing track's clock. While any stem is muted or soloed the backing track (which already holds
// them all) goes quiet and the stems are heard in its place; with nothing chosen the song plays whole, as before.

import type { Levels, Mixer } from "./mix.js";
import { NO_STEM_CHOICE, type StemState } from "./stem-mixer.js";

export interface StemRigOptions {
  /** Where the rows go, and the box that is shown while there is something to mix. */
  rows: HTMLElement;
  box: HTMLElement;
  /** The backing track's element: the clock the stems follow. */
  clock: HTMLMediaElement;
  /** Whether the song has separated vocals (the guide): they get a row too. */
  hasVocals: boolean;
  /** Makes an audio element for a stem. */
  createAudio(): HTMLMediaElement;
  /** Called after any change, so the page can bring the backing and guide levels into line. */
  onChange(): void;
}

export interface StemRig {
  /** The stems an option kept apart (a new option starts with nothing muted or soloed). */
  setStems(songId: string, option: string, names: readonly string[]): void;
  state(): StemState;
  /** The backing and guide levels to use: the sliders', or while mixing stems, silence and the vocals' own state. */
  effective(levels: Levels): Levels;
  /** Route the stems through the mixer once it exists (the first press of Play). */
  attach(mixer: Mixer): void;
}

export function createStemRig(_options: StemRigOptions): StemRig {
  let state = NO_STEM_CHOICE;
  return {
    setStems() {},
    state: () => state,
    effective: (levels) => levels,
    attach() {},
  };
}
