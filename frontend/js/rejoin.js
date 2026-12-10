// What a phone keeps so it can take its own seat again without scanning: the room, its token and its resume secret.
/** How long after the phone was last in the room it still offers to go back. */
export const REJOIN_TTL_MS = 30 * 60_000;
export function createRejoinStore(_storage, _now = () => Date.now()) {
    return { load: () => null, save: () => { }, touch: () => { }, forget: () => { } };
}
