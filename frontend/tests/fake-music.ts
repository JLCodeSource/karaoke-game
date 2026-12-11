// The "Your music" page's elements, for the page tests (the page module runs once per test file).
import { installPage, setGlobal } from "./fake-dom.ts";
import { reply } from "./helpers.ts";

export const MUSIC_IDS = ["filter", "find-all", "status", "not-set", "music-table", "music-rows", "import-selected", "select-all"];
export const FOLDER_IDS = [
  "folder-list",
  "folder-tools",
  "add-folder",
  "rescan-all",
  "folder-status",
  "folder-signin",
  "folder-signin-text",
  "folder-signin-link",
  "browser",
  "browse-path",
  "browse-up",
  "browse-list",
  "browse-add",
  "browse-close",
];

/** The folder tools' elements that are not plain divs. */
export const FOLDER_TAGS: Record<string, string> = {
  "add-folder": "button",
  "rescan-all": "button",
  "browse-up": "button",
  "browse-add": "button",
  "browse-close": "button",
  "folder-list": "ul",
  "folder-signin-link": "a",
  "browse-list": "ul",
};

export const installMusicPage = () => {
  const page = installPage([...MUSIC_IDS, ...FOLDER_IDS], {
    "find-all": "button",
    filter: "input",
    "import-selected": "button",
    "select-all": "input",
    ...FOLDER_TAGS,
  });
  page.el("folder-signin").hidden = true; // as in the markup, until the page says someone must sign in
  return page;
};

/** A server a signed-out visitor talks to: nobody signed in, the folders as given, and what first-run says (if anything). */
export function answerAsVisitor(folders: { configured: boolean; folders: unknown[] }, firstRun?: { host_exists: boolean; music_mounted: boolean; folders_chosen: boolean }): void {
  setGlobal("fetch", async (url: string) => {
    if (url === "/api/v1/me") return reply({ detail: "Not signed in" }, { status: 401 });
    if (url === "/api/v1/first-run" && firstRun) return reply(firstRun);
    if (url === "/api/v1/music/folders") return reply(folders);
    return reply({ configured: folders.configured, total: 0, files: [] });
  });
}
