// The TV desk's client (tv_desk.py): the TV hears how many remotes there are and when a mic code was asked for; a remote
// says it is here, asks for a mic code, or leaves.
/** How often a remote says it is still here: well inside the desk's 45 seconds of memory. */
export const BEAT_MS = 15_000;
/** A count that can be on a screen: a whole number, never negative. */
const isCount = (value) => typeof value === "number" && Number.isInteger(value) && value >= 0;
/** The desk's state from an event's data, or null when it is not a pair of whole numbers. */
function parseState(data) {
    let body;
    try {
        body = JSON.parse(data);
    }
    catch {
        return null;
    }
    const { remotes, mic } = (body ?? {});
    return isCount(remotes) && isCount(mic) ? { remotes, mic } : null;
}
/** The TV's side: call `onState` with the desk's state now and on every change; returns a function that stops. */
export function watchDesk(onState, { base = "", EventSourceImpl = globalThis.EventSource } = {}) {
    if (!EventSourceImpl)
        return () => { };
    const source = new EventSourceImpl(`${base}/api/v1/tv/events`);
    source.addEventListener("tv", (event) => {
        const state = parseState(event.data);
        if (state)
            onState(state);
    });
    return () => source.close();
}
/** A remote's side: take a seat at the desk (say so now, and keep saying so until it leaves). */
export function joinDesk({ base = "", fetchImpl = (input, init) => fetch(input, init), setTimer = (fn, ms) => setTimeout(fn, ms), clearTimer = (handle) => clearTimeout(handle), makeId = () => crypto.randomUUID().replaceAll("-", ""), } = {}) {
    const id = makeId();
    let timer = null;
    let left = false;
    /** One request to the desk; a desk that cannot be reached is not the remote's problem (the queue still works). */
    const send = async (method, path) => {
        try {
            await fetchImpl(`${base}/api/v1/tv/${path}`, { method });
        }
        catch {
            /* offline: the next beat tries again */
        }
    };
    const beat = () => {
        if (left)
            return;
        void send("PUT", `remotes/${id}`);
        timer = setTimer(beat, BEAT_MS);
    };
    beat();
    return {
        askMic: () => send("POST", "mic"),
        async leave() {
            left = true;
            if (timer !== null)
                clearTimer(timer);
            timer = null;
            await send("DELETE", `remotes/${id}`);
        },
    };
}
