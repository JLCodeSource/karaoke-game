// The stem mixer: mute or solo any stem of a separation option (vocals, and the drums, bass, guitar, piano and other
// that the option kept apart). The choice is plain data here; the player page turns it into levels.

/** The stems an option can keep apart, in the order the mixer shows them (the vocals are the guide track). */
export const KEPT_STEMS: readonly string[] = ["drums", "bass", "guitar", "piano", "other"];

/** Which stems are muted and which soloed. */
export interface StemState {
  muted: readonly string[];
  solo: readonly string[];
}

export const NO_STEM_CHOICE: StemState = { muted: [], solo: [] };

const flip = (names: readonly string[], name: string): string[] =>
  names.includes(name) ? names.filter((n) => n !== name) : [...names, name];

export function toggleMute(state: StemState, name: string): StemState {
  return { ...state, muted: flip(state.muted, name) };
}

export function toggleSolo(state: StemState, name: string): StemState {
  return { ...state, solo: flip(state.solo, name) };
}

/** Whether the stem is heard: with any solo only the soloed stems, otherwise all but the muted ones. */
export function isAudible(state: StemState, name: string): boolean {
  return state.solo.length > 0 ? state.solo.includes(name) : !state.muted.includes(name);
}

/** Whether the stems are being mixed by hand, in place of the backing track playing whole. */
export function isMixing(state: StemState): boolean {
  return state.muted.length > 0 || state.solo.length > 0;
}
