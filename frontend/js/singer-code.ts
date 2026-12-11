// The TV's code for one named singer's phone: who it can be asked for, and what the TV says of the answer.
import type { JoinCode } from "./join-code.js";

export interface CodeScreen {
  code(code: JoinCode, singer: string): void;
  problem(text: string): void;
}

/** The names on the turns, each once, in the order they sing. */
export function singerNames(_turns: readonly { singers: readonly string[] }[]): string[] {
  return [];
}

/** Ask for `singer`'s code and show it, or say why there is none. */
export async function askForCode(_singer: string, _joinCode: (singer: string) => Promise<JoinCode>, _screen: CodeScreen): Promise<void> {}
