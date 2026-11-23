// Global audio delay: see the tests. (Seam only: behaviour follows.)

import type { KeyValueStorage } from "./types.js";

export const AUDIO_DELAY_STEP = 0.05;
export const AUDIO_DELAY_LIMIT = 1.5;

export function clampAudioDelay(_seconds: number): number {
  return 0;
}
export function loadAudioDelay(_storage?: KeyValueStorage): number {
  return 0;
}
export function saveAudioDelay(_seconds: number, _storage?: KeyValueStorage): void {}
export function formatAudioDelay(_seconds: number): string {
  return "";
}
