// The TV page (tv.html) as its tests need it: every element it declares, as it starts.
import { readFileSync } from "node:fs";
import { installDeclaredPage, type FakePage } from "./fake-dom.ts";

const html = readFileSync(new URL("../tv.html", import.meta.url), "utf8");

export const installTvPage = (): FakePage => installDeclaredPage(html);

/** The ids the fake page has. */
export const tvPageIds: readonly string[] = [...html.matchAll(/\bid="([^"]+)"/g)].map((match) => match[1] ?? "");
