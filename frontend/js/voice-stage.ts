// The singer's voice on its way to the speakers: levelled (quiet phones and loud singers come out alike), boosted by
// the Voice level, then limited so it never clips. The level is its own, apart from the music's, kept per device.

import { readText, writeText } from "./number-storage.js";
import type { KeyValueStorage } from "./types.js";

/** The gain a full Voice level gives, on top of the levelling. */
export const VOICE_BOOST = 2;
/** The Voice level where the voice plays unasked (the TV, with a phone for a microphone). */
export const VOICE_DEFAULT = 0.7;

const KEY = "voiceLevel";

/** A level of the mix, kept between nothing and full. */
export const clampLevel = (level: number): number => Math.min(1, Math.max(0, level));

/** A compressor with this threshold and ratio, or null where the browser has none. */
function compressor(context: AudioContext, threshold: number, ratio: number): DynamicsCompressorNode | null {
  if (!context.createDynamicsCompressor) return null;
  const node = context.createDynamicsCompressor();
  node.threshold.value = threshold;
  node.ratio.value = ratio;
  return node;
}

/** Wire `source` to `destination` through the voice's stages; the gain returned takes the level times VOICE_BOOST. */
export function connectVoice(context: AudioContext, source: AudioNode, destination: AudioNode): GainNode {
  const gain = context.createGain();
  const leveller = compressor(context, -35, 4);
  const limiter = compressor(context, -6, 20);
  const chain = [leveller, gain, limiter].filter((node) => node !== null);
  chain.reduce<AudioNode>((from, to) => (from.connect(to), to), source).connect(destination);
  return gain;
}

export function loadVoiceLevel(storage: KeyValueStorage | undefined = globalThis.localStorage): number {
  const saved = Number(readText(KEY, storage) ?? NaN);
  return Number.isFinite(saved) ? clampLevel(saved) : VOICE_DEFAULT;
}

export function saveVoiceLevel(level: number, storage: KeyValueStorage | undefined = globalThis.localStorage): void {
  writeText(KEY, String(clampLevel(level)), storage);
}
