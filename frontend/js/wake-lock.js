// Keeps the phone's screen on while it is the microphone: a sleeping screen suspends the page and drops the connection.
// The Screen Wake Lock API gives the lock, but the browser drops it whenever the page is hidden, so it is asked for
// again each time the page is visible.
export function createWakeLock() {
    let wanted = false;
    let sentinel = null;
    const take = async () => {
        if (!wanted || sentinel)
            return;
        const lock = await navigator.wakeLock.request("screen");
        sentinel = lock;
        lock.addEventListener("release", () => {
            if (sentinel === lock)
                sentinel = null;
        });
    };
    document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible")
            void take();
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
