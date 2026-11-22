// Shared playhead: the audio element is the clock; a rAF loop publishes its time.

export interface Transport {
  start(): void;
  stop(): void;
  seek(t: number): void;
}

export interface TransportOptions {
  raf?: (callback: FrameRequestCallback) => number;
  caf?: (handle: number) => void;
}

export function createTransport(
  audio: HTMLMediaElement,
  onTick: (time: number) => void,
  { raf = requestAnimationFrame, caf = cancelAnimationFrame }: TransportOptions = {},
): Transport {
  let id: number | null = null;
  const tick = () => {
    onTick(audio.currentTime);
    id = raf(tick);
  };
  const start = () => { if (id === null) id = raf(tick); };
  const stop = () => {
    if (id !== null) caf(id);
    id = null;
    onTick(audio.currentTime);
  };
  audio.addEventListener("play", start);
  audio.addEventListener("pause", stop);
  audio.addEventListener("ended", stop);
  audio.addEventListener("seeked", () => onTick(audio.currentTime));
  return { start, stop, seek: (t: number) => { audio.currentTime = Math.max(0, t); onTick(audio.currentTime); } };
}
