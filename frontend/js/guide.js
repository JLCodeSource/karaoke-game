// Guide vocals: the separated vocal track played quietly under the backing track, to help learn a song.
// The backing track's <audio> stays the clock; the guide follows it (play, pause, seek, rate) and is nudged back
// whenever it drifts. The level is remembered in this browser.

const KEY = "guideVolume";
export const DRIFT_SECONDS = 0.08; // more than this apart and the guide is moved back into step

export function loadGuideVolume(storage = globalThis.localStorage) {
  try {
    const value = Number(storage?.getItem(KEY));
    return Number.isFinite(value) ? Math.min(1, Math.max(0, value)) : 0;
  } catch {
    return 0;
  }
}

export function saveGuideVolume(volume, storage = globalThis.localStorage) {
  try {
    storage?.setItem(KEY, String(Math.min(1, Math.max(0, volume))));
  } catch {
    // storage unavailable: the level lasts for this page
  }
}

export function needsResync(clockTime, guideTime, tolerance = DRIFT_SECONDS) {
  return Math.abs(clockTime - guideTime) > tolerance;
}

/**
 * Make `guide` follow `clock` (two media elements). Returns { setVolume, detach }. With volume 0 the guide is
 * paused, so it costs nothing when unused.
 */
export function followClock(clock, guide, volume = 0) {
  let level = volume;
  const align = () => {
    if (needsResync(clock.currentTime, guide.currentTime)) guide.currentTime = clock.currentTime;
  };
  const sync = () => {
    guide.playbackRate = clock.playbackRate;
    guide.volume = level;
    if (clock.paused || level === 0) {
      guide.pause();
      return;
    }
    align();
    const started = guide.play();
    started?.catch?.(() => {}); // autoplay refusals only cost the guide, never the song
  };
  const events = ["play", "pause", "seeked", "ratechange", "ended"];
  for (const name of events) clock.addEventListener(name, sync);
  clock.addEventListener("timeupdate", align);
  sync();
  return {
    setVolume(value) {
      level = Math.min(1, Math.max(0, value));
      sync();
    },
    detach() {
      for (const name of events) clock.removeEventListener(name, sync);
      clock.removeEventListener("timeupdate", align);
      guide.pause();
    },
  };
}
