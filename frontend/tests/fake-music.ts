// The "Your music" page's elements, for the page tests (the page module runs once per test file).
import { installPage } from "./fake-dom.ts";

export const MUSIC_IDS = ["filter", "find-all", "status", "not-set", "music-table", "music-rows", "import-selected", "select-all", "import-key"];
export const FOLDER_IDS = [
  "folder-list",
  "folder-tools",
  "add-folder",
  "rescan-all",
  "folder-status",
  "browser",
  "browse-path",
  "browse-up",
  "browse-list",
  "browse-add",
  "browse-close",
];

export const installMusicPage = () =>
  installPage([...MUSIC_IDS, ...FOLDER_IDS], {
    "find-all": "button",
    filter: "input",
    "import-selected": "button",
    "select-all": "input",
    "import-key": "input",
    "add-folder": "button",
    "rescan-all": "button",
    "browse-up": "button",
    "browse-add": "button",
    "browse-close": "button",
    "folder-list": "ul",
    "browse-list": "ul",
  });
