// The TV's code for one named singer's phone: who it can be asked for, and what the TV says of the answer.
import type { JoinCode } from "./join-code.js";
import { describeError } from "./errors.js";

export interface CodeScreen {
  code(code: JoinCode, singer: string): void;
  problem(text: string): void;
}

/** The names on the turns, each once, in the order they sing. */
export function singerNames(turns: readonly { singers?: readonly string[] | null | undefined }[]): string[] {
  const seen = new Set<string>();
  const names: string[] = [];
  for (const name of turns.flatMap((turn) => turn.singers ?? [])) {
    if (!seen.has(name.toLowerCase())) {
      seen.add(name.toLowerCase());
      names.push(name);
    }
  }
  return names;
}

/** Ask for `singer`'s code and show it, or say why there is none. */
export async function askForCode(singer: string, joinCode: (singer: string) => Promise<JoinCode>, screen: CodeScreen): Promise<void> {
  try {
    screen.code(await joinCode(singer), singer);
  } catch (err) {
    screen.problem(`Could not make a code for ${singer}: ${describeError(err)}`);
  }
}
