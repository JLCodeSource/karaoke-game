// What player.html starts: the party screen (the TV page's script) in party mode, the player (app.js) otherwise.
import { usePlayer } from "./party-player.js";
import { partyScreen } from "./play-mode.js";

/** An element of the page, as far as this needs it. */
interface StartElement {
  hidden: boolean;
  remove(): void;
  cloneNode(deep: boolean): Node;
  replaceChildren(...nodes: Node[]): void;
}

/** The part of `document` this needs. */
interface StartPage {
  body: { classList: { add(name: string): void } };
  getElementById(id: string): StartElement | null;
}

/** What app.js offers the party screen. */
interface Player {
  startPlayer(search: string, host: object): Promise<void>;
  stopPlayer(): Promise<void>;
}

/**
 * Start the party screen, or the player. In party mode the player's page moves into the party screen's stage afresh for
 * each turn (a copy of its nodes is kept here), and `host` is the page its songs report to: the page itself.
 */
export async function startPlaying(search: string, document: StartPage, load: (module: string) => Promise<unknown>, host: object = {}): Promise<void> {
  if (!partyScreen(search)) {
    await load("./app.js");
    return;
  }
  document.body.classList.add("party"); // the party screen's styles (css/tv.css) apply to a page with this class
  const party = document.getElementById("party");
  if (party) party.hidden = false;
  const app = (await load("./app.js")) as Player;
  const page = document.getElementById("player-page");
  const stage = document.getElementById("tv-stage");
  if (page && stage) {
    const template = page.cloneNode(true); // the page's own nodes: a copy goes into the stage for each turn
    page.remove(); // its elements are the stage's now, one set at a time
    usePlayer({
      async start(query) {
        await app.stopPlayer();
        stage.replaceChildren(template.cloneNode(true));
        await app.startPlayer(query, host);
      },
      stop: () => app.stopPlayer(),
    });
  }
  await load("./tv-page.js");
}
