// The phone remote's page (remote.html). Wiring only: remote.ts decides, this draws.
import { byId as $ } from "./dom.js";
import { listSongs } from "./ingest.js";
import { debounce } from "./library.js";
import { createQueueClient, describeTurn, describeSingers } from "./queue.js";
import { createRemote, type RemoteScreen } from "./remote.js";

const SKIP_TEXT = "Tap again to skip";
let nextText = "";
let confirming = false;
const showNext = (): void => {
  $("remote-next").textContent = confirming ? SKIP_TEXT : nextText;
  $("remote-next").className = confirming ? "confirming" : "";
};

function button(text: string, label: string, onclick: () => void, disabled = false): HTMLButtonElement {
  const el = document.createElement("button");
  el.textContent = text;
  el.setAttribute("aria-label", label);
  el.disabled = disabled;
  el.onclick = onclick;
  return el;
}

const screen: RemoteScreen = {
  show({ now, waiting, next }) {
    $("remote-who").textContent = now ? describeSingers(now.singers) : "";
    $("remote-song").textContent = now?.title ?? "";
    nextText = next.text;
    $<HTMLButtonElement>("remote-next").disabled = next.disabled;
    showNext();
    $("remote-queue-empty").hidden = waiting.length > 0;
    $("remote-queue").replaceChildren(
      ...waiting.map(({ turn, canUp, canDown }) => {
        const li = document.createElement("li");
        const text = document.createElement("span");
        text.className = "turn";
        text.textContent = describeTurn(turn);
        const name = describeTurn(turn);
        li.append(
          text,
          button("↑", `Earlier: ${name}`, () => void remote.move(turn.entry_id, -1), !canUp),
          button("↓", `Later: ${name}`, () => void remote.move(turn.entry_id, 1), !canDown),
          button("✕", `Remove: ${name}`, () => void remote.remove(turn.entry_id)),
        );
        return li;
      }),
    );
  },
  results(songs) {
    $("remote-results-empty").hidden = songs.length > 0;
    $("remote-results").replaceChildren(
      ...songs.map((song) => {
        const li = document.createElement("li");
        const label = document.createElement("span");
        label.className = "song";
        label.textContent = song.label;
        li.append(label);
        for (const text of song.badges) {
          const badge = document.createElement("span");
          badge.className = "badge";
          badge.textContent = text;
          li.append(badge);
        }
        if (song.playable) li.append(button("Add", `Add ${song.label}`, () => void remote.add(song, $<HTMLInputElement>("remote-singers").value, $<HTMLInputElement>("remote-fair").checked)));
        else li.className = "unplayable";
        return li;
      }),
    );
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
