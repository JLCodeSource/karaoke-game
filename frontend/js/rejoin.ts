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

const KEY = "phone-rejoin";

interface Kept extends Rejoin {
  seen: number;
}

function parse(text: string): Kept | null {
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    return null;
  }
  const { room, token, secret, seen } = (value ?? {}) as Partial<Record<keyof Kept, unknown>>;
  return typeof room === "string" && typeof token === "string" && typeof secret === "string" && typeof seen === "number"
    ? { room, token, secret, seen }
    : null;
}

/** The seat kept in `storage` (`localStorage`: it outlives the tab), and in memory where storage is blocked. */
export function createRejoinStore(storage: RejoinStorage | null, now: () => number = () => Date.now()): RejoinStore {
  const read = (): string | null => {
    try {
      return storage?.getItem(KEY) ?? null;
    } catch {
      return null;
    }
  };
  const text = read();
  let kept: Kept | null = text === null ? null : parse(text);
  const write = (next: Kept | null): void => {
    kept = next;
    try {
      if (next) storage?.setItem(KEY, JSON.stringify(next));
      else storage?.removeItem(KEY);
    } catch {
      // storage blocked: the seat lasts only as long as this page
    }
  };
  return {
    load() {
      if (kept && now() - kept.seen >= REJOIN_TTL_MS) write(null);
      return kept && { room: kept.room, token: kept.token, secret: kept.secret };
    },
    save: ({ room, token, secret }) => write({ room, token, secret, seen: now() }),
    touch() {
      if (kept) write({ ...kept, seen: now() });
    },
    forget: () => write(null),
  };
}
