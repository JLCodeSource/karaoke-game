// Keeps the phone's screen on while it is the microphone: a sleeping screen suspends the page and drops the connection.
// The Screen Wake Lock API gives the lock, but the browser drops it whenever the page is hidden, so it is asked for
// again each time the page is visible. A refused or lost lock is reported through `onNote`; it never stops the call.

const NOTES = {
  fallback: "This browser cannot lock the screen, so the page is playing a video you cannot see to keep it awake. If the screen still sleeps, raise the phone's screen timeout.",
  lost: "The screen may sleep: the phone took the screen lock back. Your voice keeps going to the player while this page is open.",
  refused: (why: string) => `Could not keep the screen on (${why}). Your voice is still going to the player: keep this page in front and the screen awake.`,
};

const reason = (e: unknown): string => (e instanceof Error ? e.message : String(e));

export interface WakeLock {
  /** Hold the screen on from now until `release()`. Never rejects: trouble goes to `onNote`. */
  keep(): Promise<void>;
  release(): Promise<void>;
}

/**
 * `onNote(text)` says what the singer should know; `onNote(null)` clears it. `fallback` is a muted, looping, inline
 * video that is played where the API is missing: a playing video also keeps a phone awake.
 */
export function createWakeLock(onNote: (text: string | null) => void, fallback: HTMLVideoElement): WakeLock {
  let wanted = false;
  let sentinel: WakeLockSentinel | null = null;

  const playFallback = async (): Promise<void> => {
    try {
      await fallback.play();
      onNote(NOTES.fallback);
    } catch (e) {
      onNote(NOTES.refused(reason(e)));
    }
  };

  const take = async (): Promise<void> => {
    if (!wanted || sentinel) return;
    if (!navigator.wakeLock) return playFallback();
    try {
      const lock = await navigator.wakeLock.request("screen");
      if (!wanted) return void (await lock.release());
      sentinel = lock;
      lock.addEventListener("release", () => {
        if (sentinel !== lock) return;
        sentinel = null;
        // the browser drops it in the background by design; only a loss while showing is news
        if (wanted && document.visibilityState === "visible") {
          onNote(NOTES.lost);
        }
      });
      onNote(null);
    } catch (e) {
      onNote(NOTES.refused(reason(e)));
    }
  };

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") void take();
  });

  return {
    keep() {
      wanted = true;
      return take();
    },
    async release() {
      wanted = false;
      const held = sentinel;
      sentinel = null;
      onNote(null);
      fallback.pause();
      await held?.release();
    },
  };
}
