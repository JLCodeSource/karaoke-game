// The phone remote's page (remote.html). Wiring only: remote.ts decides, this draws.
import { byId as $, makeButton } from "./dom.js";
import { listSongs } from "./ingest.js";
import { debounce } from "./library.js";
import { createQueueClient, describeTurn, describeSingers } from "./queue.js";
import { createRemote, type RemoteScreen, type SongChoice, type WaitingRow } from "./remote.js";

const SKIP_TEXT = "Tap again to skip";
let nextText = "";
let confirming = false;
const showNext = (): void => {
  $("remote-next").textContent = confirming ? SKIP_TEXT : nextText;
  $("remote-next").classList.toggle("confirming", confirming);
};

/** A list row that starts with its text in a span of this class. */
function row(className: string, text: string): HTMLLIElement {
  const li = document.createElement("li");
  const span = document.createElement("span");
  span.className = className;
  span.textContent = text;
  li.append(span);
  return li;
}

/** A waiting turn, with earlier, later and remove buttons when this phone may change it. */
function turnRow({ turn, canUp, canDown, canChange }: WaitingRow): HTMLLIElement {
  const name = describeTurn(turn);
  const li = row("turn", name);
  if (canChange) {
    // someone else's turn on a guest's phone has no buttons: only they, or a host, may change it
    li.append(
      makeButton("↑", `Earlier: ${name}`, () => void remote.move(turn.entry_id, -1), !canUp),
      makeButton("↓", `Later: ${name}`, () => void remote.move(turn.entry_id, 1), !canDown),
      makeButton("✕", `Remove: ${name}`, () => void remote.remove(turn.entry_id)),
    );
  }
  return li;
}

/** A song in the search results, its badges, and an Add button when it is ready to sing. */
function songRow(song: SongChoice): HTMLLIElement {
  const li = row("song", song.label);
  for (const text of song.badges) {
    const badge = document.createElement("span");
    badge.className = "badge";
    badge.textContent = text;
    li.append(badge);
  }
  if (song.playable) li.append(makeButton("Add", `Add ${song.label}`, () => void remote.add(song, $<HTMLInputElement>("remote-singers").value, $<HTMLInputElement>("remote-fair").checked)));
  else li.className = "unplayable";
  return li;
}

const screen: RemoteScreen = {
  show({ now, waiting, next }) {
    $("remote-who").textContent = now ? describeSingers(now.singers) : "";
    $("remote-song").textContent = now?.title ?? "";
    nextText = next.text;
    $<HTMLButtonElement>("remote-next").disabled = next.disabled;
    showNext();
    $("remote-queue-empty").hidden = waiting.length > 0;
    $("remote-queue").replaceChildren(...waiting.map(turnRow));
  },
  results(songs, empty) {
    $("remote-results-empty").hidden = songs.length > 0;
    $("remote-results-empty").textContent = empty;
    $("remote-results").replaceChildren(...songs.map(songRow));
  },
  notice(text) {
    $("remote-notice").hidden = text === null;
    $("remote-notice").textContent = text ?? "";
  },
  problem(text) {
    $("remote-problem").hidden = text === null;
    $("remote-problem").textContent = text ?? "";
  },
  confirming(on) {
    confirming = on;
    showNext();
  },
};

const remote = createRemote({ queue: createQueueClient(), screen, listSongs: (params) => listSongs({ params }) });

$("remote-next").onclick = () => remote.skip();
$("remote-form").onsubmit = (event) => event.preventDefault(); // Enter in a field must not reload the page
$("remote-search").oninput = debounce(() => void remote.search($<HTMLInputElement>("remote-search").value), 250);
remote.start();
void remote.search("");
