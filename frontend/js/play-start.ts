// What player.html starts: the party screen (the TV page's script) in party mode, the player (app.js) otherwise.
import { partyScreen } from "./play-mode.js";

/** The part of `document` this needs. */
interface StartPage {
  body: { classList: { add(name: string): void } };
  getElementById(id: string): { hidden: boolean } | null;
}

export async function startPlaying(search: string, document: StartPage, load: (module: string) => Promise<unknown>, _host: object = {}): Promise<void> {
  if (!partyScreen(search)) {
    await load("./app.js");
    return;
  }
  document.body.classList.add("party"); // the party screen's styles (css/tv.css) apply to a page with this class
  const party = document.getElementById("party");
  if (party) party.hidden = false;
  await load("./tv-page.js");
}
