// Keeps the phone's screen on while it is the microphone: a sleeping screen suspends the page and drops the connection.
// The Screen Wake Lock API gives the lock, but the browser drops it whenever the page is hidden, so it is asked for
// again each time the page is visible. A refused or lost lock is reported through `onNote`; it never stops the call.
/**
 * `onNote(text)` says what the singer should know; `onNote(null)` clears it. `fallback` is a muted, looping, inline
 * video that is played where the API is missing: a playing video also keeps a phone awake.
 */
export function createWakeLock(onNote, fallback) {
    let wanted = false;
    let sentinel = null;
    const couldNot = (e) => onNote(`Could not keep the screen on (${e instanceof Error ? e.message : String(e)}). Your voice is still going to the player: keep this page in front and the screen awake.`);
    const playFallback = async () => {
        try {
            await fallback.play();
            onNote("This browser cannot lock the screen, so the page is playing a video you cannot see to keep it awake. If the screen still sleeps, raise the phone's screen timeout.");
        }
        catch (e) {
            couldNot(e);
        }
    };
    const take = async () => {
        if (!wanted || sentinel)
            return;
        if (!navigator.wakeLock)
            return playFallback();
        try {
            const lock = await navigator.wakeLock.request("screen");
            if (!wanted)
                return void (await lock.release());
            sentinel = lock;
            lock.addEventListener("release", () => {
                if (sentinel !== lock)
                    return;
                sentinel = null;
                // the browser drops it in the background by design; only a loss while showing is news
                if (wanted && document.visibilityState === "visible") {
                    onNote("The screen may sleep: the phone took the screen lock back. Your voice keeps going to the player while this page is open.");
                }
            });
            onNote(null);
        }
        catch (e) {
            couldNot(e);
        }
    };
    document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible")
            void take();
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
