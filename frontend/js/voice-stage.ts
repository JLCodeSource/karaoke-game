// The singer's voice on its way to the speakers (stub).
import type { KeyValueStorage } from "./types.js";

export const VOICE_BOOST = 1;
export const VOICE_DEFAULT = 0;

export function connectVoice(context: AudioContext, _source: AudioNode, _destination: AudioNode): GainNode {
  return context.createGain();
}

export function loadVoiceLevel(_storage?: KeyValueStorage): number {
  return 0;
}

export function saveVoiceLevel(_level: number, _storage?: KeyValueStorage): void {}
