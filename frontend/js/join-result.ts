// The line that ends a turn with two voices: one performance for a duet, a head-to-head for singers who compete.
import type { Join } from "./phone.js";

interface Voice {
  name: string;
  score: number;
}

/** What a second singer's score says of how they joined the turn. */
const JOIN_NOTES: Record<Join, string> = { "": "", duet: " (duet)", compete: " (competing)" };
export const joinNote = (how: Join): string => JOIN_NOTES[how];

const headToHead = (first: Voice, second: Voice): string => {
  if (first.score === second.score) return `${first.name} and ${second.name} tie at ${first.score}`;
  const [win, lose] = first.score > second.score ? [first, second] : [second, first];
  return `${win.name} beats ${lose.name}, ${win.score} to ${lose.score}`;
};

export function joinedResult(how: Join, first: Voice, second: Voice): string {
  if (how === "duet") return `${first.name} & ${second.name}, a duet: ${Math.round((first.score + second.score) / 2)}`;
  if (how === "compete") return headToHead(first, second);
  return `${second.name}: ${second.score}`;
}
