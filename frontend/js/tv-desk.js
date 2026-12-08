// The TV desk's client (tv_desk.py): the TV hears how many remotes there are and when a mic code was asked for; a remote
// says it is here, asks for a mic code, or leaves. (Stub: filled in by the next commit.)
/** The TV's side: call `onState` with the desk's state now and on every change; returns a function that stops. */
export function watchDesk(onState, options = {}) {
    void onState;
    void options;
    return () => { };
}
/** A remote's side: take a seat at the desk (say so now, and keep saying so). */
export function joinDesk(options = {}) {
    void options;
    return { askMic: async () => { }, leave: async () => { } };
}
