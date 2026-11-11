// Shared playhead: the audio element is the clock; a rAF loop publishes its time.

export function createTransport(audio, onTick, { raf = requestAnimationFrame, caf = cancelAnimationFrame } = {}) {
  let id = null;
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
  return { start, stop, seek: (t) => { audio.currentTime = Math.max(0, t); onTick(audio.currentTime); } };
}
