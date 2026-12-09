// The library's naming controls: find the real name of a file whose tags hold a placeholder ("Track 01"), keep one the host
// picks, and undo a rename. Hosts only (home-page.ts adds them to a row for a host).
import { make, makeButton } from "./dom.js";
import type { LibraryItem } from "./home-library.js";
import { chooseName, nameCandidates, undoRename, type NameCandidate, type NameCandidates } from "./music.js";

export const RENAME_WARNING = "This changes your music library outside the game: the file gets a new name on disk, and other apps will see the new name too.";
export const RENAME_OFF = "Renaming files is off: the music folder is mounted read-only. To turn it on, see docs/storage.md (MUSIC_READ_ONLY=false).";
const LOOKUP_FAILED = "The online lookup failed, so only the folder was checked. Try again later.";
const NOTHING_FOUND = "No name found.";
const SOURCE_WORDS: Record<NameCandidate["source"], string> = { cue: "cue sheet", playlist: "playlist", folder: "folder", fingerprint: "audio match" };

export interface NameHooks {
  /** A name was kept or a rename undone: what happened, in words. */
  done: (words: string) => Promise<void> | void;
  /** A request failed or was refused. */
  failed: (err: unknown) => void;
}

/** Run `work`; a failure goes to the page's hook (and `cleanup` runs first, to give the control back). */
async function attempt(hooks: NameHooks, work: () => Promise<void>, cleanup: () => void = () => undefined): Promise<void> {
  try {
    await work();
  } catch (err) {
    cleanup();
    hooks.failed(err);
  }
}

const wording = ({ artist, title }: Pick<NameCandidate, "artist" | "title">): string => `${artist} - ${title}`;

/** The rename option: a ticked-off checkbox with its warning, or the reason it is not offered. */
function renameOption(canRename: boolean): { element: HTMLElement; ticked: () => boolean } {
  const element = make("div", "name-rename");
  if (!canRename) {
    element.append(make("p", "", RENAME_OFF));
    return { element, ticked: () => false };
  }
  const box = document.createElement("input");
  box.setAttribute("type", "checkbox");
  box.checked = false;
  const label = make("label");
  label.append(box, " Also rename the file");
  element.append(label, make("p", "none", RENAME_WARNING));
  return { element, ticked: () => box.checked };
}

function candidateRow(c: NameCandidate, item: LibraryItem, rename: () => boolean, hooks: NameHooks): HTMLElement {
  const line = make("div", "name-candidate", `${wording(c)} (${SOURCE_WORDS[c.source]}) `);
  const use = makeButton("Use this", `Use ${wording(c)} as the name`, () => {
    use.disabled = true;
    return attempt(
      hooks,
      async () => {
        const renamed = rename();
        await chooseName(Number(item.fileId), { title: c.title, artist: c.artist, rename: renamed }, { host: true });
        await hooks.done(`Saved the name ${wording(c)}${renamed ? ", and renamed the file" : ""}.`);
      },
      () => (use.disabled = false),
    );
  });
  line.append(use);
  return line;
}

function drawPanel(panel: HTMLElement, found: NameCandidates, item: LibraryItem, hooks: NameHooks): void {
  panel.replaceChildren();
  if (found.lookup_failed) panel.append(make("p", "none", LOOKUP_FAILED));
  if (!found.candidates.length) {
    if (!found.lookup_failed) panel.append(make("p", "", NOTHING_FOUND));
    return;
  }
  const option = renameOption(found.can_rename);
  panel.append(...found.candidates.map((c) => candidateRow(c, item, option.ticked, hooks)), option.element);
}

/** The controls for one row: Find the name for an unknown name, Undo rename for a renamed file; null when neither applies. */
export function nameControls(item: LibraryItem, hooks: NameHooks): HTMLElement | null {
  if (item.fileId === null || (!item.nameUnknown && item.renamedFrom === null)) return null;
  const controls = make("div", "names");
  const panel = make("div", "name-panel");
  if (item.nameUnknown) {
    controls.append(
      makeButton("Find the name", `Find the name of ${item.title}`, () => {
        panel.replaceChildren(make("p", "", "Looking…"));
        return attempt(
          hooks,
          async () => drawPanel(panel, await nameCandidates(Number(item.fileId)), item, hooks),
          () => panel.replaceChildren(),
        );
      }),
    );
  }
  if (item.renamedFrom !== null) {
    controls.append(
      makeButton("Undo rename", `Put back the old file name of ${item.title}`, () =>
        attempt(hooks, async () => {
          await undoRename(Number(item.fileId), { host: true });
          await hooks.done("Put the old file name back.");
        }),
      ),
    );
  }
  controls.append(panel);
  return controls;
}
