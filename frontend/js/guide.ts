// Guide vocals: the separated vocal track played quietly under the backing track, to help learn a song.
// The backing track's <audio> stays the clock; the guide follows it (play, pause, seek, rate) and is nudged back
// whenever it drifts. Its level is the mixer's business (mix.js); here it is only switched on or off.

export const DRIFT_SECONDS = 0.08; // more than this apart and the guide is moved back into step

export function needsResync(clockTime: number, guideTime: number, tolerance = DRIFT_SECONDS): boolean {
  return Math.abs(clockTime - guideTime) > tolerance;
}

/**
 * Make `guide` follow `clock` (two media elements). Returns { setActive, detach }. While inactive (its level is 0)
 * the guide is paused, so it costs nothing when unused.
 */
export interface GuideFollower {
  setActive(value: boolean): void;
  detach(): void;
}

export function followClock(clock: HTMLMediaElement, guide: HTMLMediaElement, active = false): GuideFollower {
  let on = active;
  const align = () => {
    if (needsResync(clock.currentTime, guide.currentTime)) guide.currentTime = clock.currentTime;
  };
  const sync = () => {
    guide.playbackRate = clock.playbackRate;
    if (clock.paused || !on) {
      guide.pause();
      return;
    }
    align();
    const started = guide.play();
    started.catch(() => {}); // autoplay refusals only cost the guide, never the song
  };
  const events: string[] = ["play", "pause", "seeked", "ratechange", "ended"];
  for (const name of events) clock.addEventListener(name, sync);
  clock.addEventListener("timeupdate", align);
  sync();
  return {
    setActive(value: boolean) {
      on = Boolean(value);
      sync();
    },
    detach() {
      for (const name of events) clock.removeEventListener(name, sync);
      clock.removeEventListener("timeupdate", align);
      guide.pause();
    },
  };
}
