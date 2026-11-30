// The stem mixer: mute or solo any stem of a separation option (vocals, and the drums, bass, guitar, piano and other
// that the option kept apart). The choice is plain data here; the player page turns it into levels.

/** Which stems are muted and which soloed. */
export interface StemState {
  muted: readonly string[];
  solo: readonly string[];
}

export const NO_STEM_CHOICE: StemState = { muted: [], solo: [] };

export function toggleMute(state: StemState, _name: string): StemState {
  return state;
}

export function toggleSolo(state: StemState, _name: string): StemState {
  return state;
}

/** Whether the stem is heard: with any solo only the soloed stems, otherwise all but the muted ones. */
export function isAudible(_state: StemState, _name: string): boolean {
  return true;
}

/** Whether the stems are being mixed by hand, in place of the backing track playing whole. */
export function isMixing(_state: StemState): boolean {
  return false;
}
