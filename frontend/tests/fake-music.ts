// The "Your music" page's elements, for the page tests (the page module runs once per test file).
import { installPage } from "./fake-dom.ts";

export const MUSIC_IDS = ["filter", "find-all", "status", "not-set", "music-table", "music-rows", "import-selected", "select-all", "import-key"];

export const installMusicPage = () =>
  installPage(MUSIC_IDS, {
    "find-all": "button",
    filter: "input",
    "import-selected": "button",
    "select-all": "input",
    "import-key": "input",
  });
