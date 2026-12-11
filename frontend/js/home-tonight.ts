// The night's queue beside the library: who sings what next, kept live. A turn can be moved or removed by whoever queued
// it, and any turn by a host (the server enforces it).
import { byId as $, make, makeButton, say } from "./dom.js";
import { createQueueClient, describeQueueError, describeTurn, inOrder, mayChange, nextWaiting, turnUrl, type Turn } from "./queue.js";

const queue = createQueueClient();
/** Below this width the queue starts folded away, so the song list comes first. */
const NARROW = "(max-width: 800px)";

const fail = (err: unknown): void => say("tonight-error", describeQueueError(err));

/** One turn, with the move and remove buttons when this viewer may use them; the one singing is left alone. */
function row(turn: Turn, host: boolean | undefined): HTMLLIElement {
  const singing = turn.status === "singing";
  const li = make("li", singing ? "singing" : "");
  li.append(make("span", "", `${singing ? "Now: " : ""}${describeTurn(turn)}`));
  if (singing || !mayChange(turn, host)) return li;
  const controls: [string, string, () => Promise<unknown>][] = [
    ["↑", "Earlier", () => queue.move(turn.entry_id, -1)],
    ["↓", "Later", () => queue.move(turn.entry_id, 1)],
    ["✕", "Remove", () => queue.remove(turn.entry_id)],
  ];
  for (const [text, label, change] of controls) {
    li.append(makeButton(text, `${label}: ${describeTurn(turn)}`, () => change().catch(fail))); // the queue event redraws
  }
  return li;
}

/** Finish the current turn on the server, start the next and open it in the player. */
async function startNext(): Promise<void> {
  try {
    const turn = await queue.next();
    if (turn) location.href = `player.html${turnUrl(turn)}`;
    else say("tonight-error", "Nobody is waiting in the queue.");
  } catch (err) {
    fail(err);
  }
}

/** The button that starts the next turn: named for where the night is, off when nobody is waiting. */
function drawStart(turns: readonly Turn[]): void {
  const start = $<HTMLButtonElement>("tonight-next");
  start.textContent = turns.some((t) => t.status === "singing") ? "Next turn" : "Start the first turn";
  start.disabled = !nextWaiting(turns);
}

async function draw(): Promise<void> {
  try {
    const { turns, host } = await queue.list();
    say("tonight-error", null);
    $("tonight-title").textContent = `Tonight's queue (${turns.length})`;
    $("tonight-list").replaceChildren(...turns.map((turn) => row(turn, host)));
    $("tonight-empty").hidden = turns.length > 0;
    drawStart(turns);
  } catch (err) {
    $("tonight-list").replaceChildren();
    $("tonight-empty").hidden = true;
    drawStart([]);
    fail(err);
  }
}
const refresh = inOrder(draw);

$<HTMLDetailsElement>("tonight").open = !matchMedia(NARROW).matches;
$<HTMLButtonElement>("tonight-next").onclick = () => void startNext();
queue.subscribe(() => void refresh());
void refresh();
