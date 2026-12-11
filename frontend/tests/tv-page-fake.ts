// The TV page (the party screen, in player.html) as its tests need it: every element it declares, as it starts.
import { readFileSync } from "node:fs";
import { installDeclaredPage, setGlobal, type FakePage } from "./fake-dom.ts";

const html = readFileSync(new URL("../player.html", import.meta.url), "utf8");

export const installTvPage = (): FakePage => installDeclaredPage(html);

/** The ids the fake page has. */
export const tvPageIds: readonly string[] = [...html.matchAll(/\bid="([^"]+)"/g)].map((match) => match[1] ?? "");

/** An EventSource whose server never says anything, for tests that do not change the queue. */
export function installQuietEvents(): void {
  setGlobal("EventSource", class { addEventListener(): void {} close(): void {} });
}
