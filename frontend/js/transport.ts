// Shared playhead: the audio element is the clock; a rAF loop publishes its time.

export interface Transport {
  start(): void;
  stop(): void;
  seek(t: number): void;
  /** Let go for good: no more frames, and the audio's events no longer reach it. */
  release(): void;
}

export interface TransportOptions {
  raf?: (callback: FrameRequestCallback) => number;
  caf?: (handle: number) => void;
  /** The clock frames are paced by, in ms. */
  now?: () => number;
  /** The least time between published frames, in ms (0: every frame). */
  gapMs?: () => number;
}

export function createTransport(
  audio: HTMLMediaElement,
  onTick: (time: number) => void,
  { raf = requestAnimationFrame, caf = cancelAnimationFrame, now = () => performance.now(), gapMs = () => 0 }: TransportOptions = {},
): Transport {
  let id: number | null = null;
  let lastMs = -Infinity;
  let released = false;
  const tick = () => {
    if (released) return;
    const ms = now();
    if (ms - lastMs >= gapMs()) {
      lastMs = ms;
      onTick(audio.currentTime);
    }
    id = raf(tick);
  };
  const start = () => { if (id === null) id = raf(tick); };
  const stop = () => {
    if (id !== null) caf(id);
    id = null;
    onTick(audio.currentTime);
  };
  const seeked = () => onTick(audio.currentTime);
  audio.addEventListener("play", start);
  audio.addEventListener("pause", stop);
  audio.addEventListener("ended", stop);
  audio.addEventListener("seeked", seeked);
  const release = () => {
    released = true;
    if (id !== null) caf(id);
    id = null;
    audio.removeEventListener("play", start);
    audio.removeEventListener("pause", stop);
    audio.removeEventListener("ended", stop);
    audio.removeEventListener("seeked", seeked);
  };
  return { start, stop, seek: (t: number) => { audio.currentTime = Math.max(0, t); onTick(audio.currentTime); }, release };
}

/** The slice of an AudioContext that says how late its sound reaches the ear. */
export interface LatencyReport {
  outputLatency?: number;
  baseLatency?: number;
}

const MAX_OUTPUT_DELAY = 1; // a wild report (some browsers give seconds of nonsense) must not throw the display off

/**
 * Seconds between the audio element's clock and the sound leaving the speaker. `currentTime` is where the decoder is;
 * a Bluetooth sink adds 0.2-0.5 s on top. Browsers report it as `outputLatency` (the device) when they can, which
 * already includes the context's own buffering; otherwise `baseLatency` is the best known part.
 */
export function outputDelay(context: LatencyReport | null | undefined): number {
  if (!context) return 0;
  const ok = (v: number | undefined): v is number => typeof v === "number" && Number.isFinite(v) && v > 0;
  const seconds = ok(context.outputLatency) ? context.outputLatency : ok(context.baseLatency) ? context.baseLatency : 0;
  return Math.min(seconds, MAX_OUTPUT_DELAY);
}

/** Everything between the element's clock and the sound reaching the ear: key-shifter, browser-reported output, the singer's own setting. */
export function heardDelay(shifter: number, context: LatencyReport | null | undefined, extra: number): number {
  return shifter + outputDelay(context) + extra;
}
