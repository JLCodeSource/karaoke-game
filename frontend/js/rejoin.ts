// What a phone keeps so it can take its own seat again without scanning: the room, its token and its resume secret.

export interface Rejoin {
  room: string;
  token: string;
  secret: string;
}

export interface RejoinStore {
  load(): Rejoin | null;
  save(rejoin: Rejoin): void;
  touch(): void;
  forget(): void;
}

export type RejoinStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/** How long after the phone was last in the room it still offers to go back. */
export const REJOIN_TTL_MS = 30 * 60_000;

export function createRejoinStore(_storage: RejoinStorage | null, _now: () => number = () => Date.now()): RejoinStore {
  return { load: () => null, save: () => {}, touch: () => {}, forget: () => {} };
}
