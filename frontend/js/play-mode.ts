// The playing page's two modes: solo (player.html: one person at this device) and party (tv.html: the night's screen,
// which runs the player in its frame).
import type { Turn } from "./queue.js";

export type PlayMode = "solo" | "party";

/** The mode the address asks for. */
export function playMode(_search: string): PlayMode {
  return "solo";
}

/** The party screen, with whatever else the address carried. */
export function partyUrl(_search: string): string {
  return "";
}
