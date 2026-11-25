// Keeps the phone's screen on while it is the microphone: a sleeping screen suspends the page and drops the connection.
// The Screen Wake Lock API gives the lock, but the browser drops it whenever the page is hidden, so it is asked for
// again each time the page is visible.

export interface WakeLock {
  /** Hold the screen on from now until `release()`. */
  keep(): Promise<void>;
  release(): Promise<void>;
}

export function createWakeLock(): WakeLock {
  let wanted = false;
  let sentinel: WakeLockSentinel | null = null;

  const take = async (): Promise<void> => {
    if (!wanted || sentinel) return;
    const lock = await navigator.wakeLock.request("screen");
    sentinel = lock;
    lock.addEventListener("release", () => {
      if (sentinel === lock) sentinel = null;
    });
  };

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") void take();
  });

  return {
    async keep() {
      wanted = true;
      await take();
    },
    async release() {
      wanted = false;
      const held = sentinel;
      sentinel = null;
      await held?.release();
    },
  };
}
