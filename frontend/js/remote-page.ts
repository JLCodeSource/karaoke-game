// The phone remote's page (remote.html). Wiring only: remote.ts decides, this draws.
import { whoAmI } from "./account.js";
import { byId as $, makeBadge, makeButton, say } from "./dom.js";
import { listSongs } from "./ingest.js";
import { debounce } from "./library.js";
import { createQueueClient, describeTurn, describeSingers } from "./queue.js";
import { joinDesk } from "./tv-desk.js";
import { createRemote, type RemoteScreen, type SongChoice, type WaitingRow } from "./remote.js";

const SKIP_TEXT = "Tap again to skip";
let nextText = "";
let confirming = false;
const showNext = (): void => {
  $("remote-next").textContent = confirming ? SKIP_TEXT : nextText;
  $("remote-next").classList.toggle("confirming", confirming);
};

const singersBox = (): HTMLInputElement => $<HTMLInputElement>("remote-singers");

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
  li.append(...song.badges.map(makeBadge));
  if (song.playable) li.append(makeButton("Add", `Add ${song.label}`, () => void remote.add(song, singersBox().value, $<HTMLInputElement>("remote-fair").checked)));
  else li.className = "unplayable";
  return li;
}

const screen: RemoteScreen = {
  show({ now, waiting, next, duet, takeover, asking }) {
    $("remote-duet").hidden = !duet;
    $("remote-takeover").hidden = !takeover;
    $("remote-asking").hidden = !asking;
    $("remote-asking-text").textContent = asking ? `${asking} wants to take over your turn.` : "";
    $("remote-who").textContent = now ? describeSingers(now.singers) : "";
    $("remote-song").textContent = now?.title ?? "";
    nextText = next.text;
    $<HTMLButtonElement>("remote-next").disabled = next.disabled;
    showNext();
    $("remote-queue-empty").hidden = waiting.length > 0;
    $("remote-queue").replaceChildren(...waiting.map(turnRow));
  },
  results(songs, empty) {
    say("remote-results-empty", songs.length ? null : empty);
    $("remote-results").replaceChildren(...songs.map(songRow));
  },
  notice: (text) => say("remote-notice", text),
  problem: (text) => say("remote-problem", text),
  confirming(on) {
    confirming = on;
    showNext();
  },
  left: () => location.assign("/"), // the app's home page: where a laptop used as a remote came from
};

const remote = createRemote({ queue: createQueueClient(), screen, desk: joinDesk(), listSongs: (params) => listSongs({ params }) });

$("remote-duet").onclick = () => void remote.join($<HTMLInputElement>("remote-singers").value);
$("remote-takeover").onclick = () => void remote.takeOver($<HTMLInputElement>("remote-singers").value);
$("remote-allow").onclick = () => void remote.answer(true);
$("remote-refuse").onclick = () => void remote.answer(false);
$("remote-next").onclick = () => remote.skip();
$("remote-add-mic").onclick = () => remote.addMic();
$("remote-disconnect").onclick = () => remote.disconnect();
$("remote-form").onsubmit = (event) => event.preventDefault(); // Enter in a field must not reload the page
$("remote-search").oninput = debounce(() => void remote.search($<HTMLInputElement>("remote-search").value), 250);
remote.start();
// a signed-in singer sings what they queue, unless the box says otherwise (emptied: anyone)
void whoAmI().then((me) => {
  if (me && !singersBox().value) singersBox().value = me.name;
});
void remote.search("");
