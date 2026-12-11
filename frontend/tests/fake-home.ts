// The home page's (the song library's) elements, for the page tests (the page module runs once per test file).
import { installPage } from "./fake-dom.ts";
import { FOLDER_IDS, FOLDER_TAGS } from "./fake-music.ts";

export const HOME_IDS = ["search", "tab-ready", "tab-pool", "queue", "queue-title", "queue-list", "view-panel", "pick-head", "has-lyrics", "has-pitch", "name-unknown", "status", "not-set", "library-table", "library-rows", "select-all", "process-selected", "lookup-bar", "find-lyrics", "stop-lookup", "lookup-status", "tonight-singer", "tonight-fair", "library-sort"];

export const installHomePage = () => {
  const page = installPage([...HOME_IDS, ...FOLDER_IDS], {
    ...FOLDER_TAGS,
    search: "input",
    "tab-ready": "button",
    "tab-pool": "button",
    "queue-list": "ul",
    "has-lyrics": "input",
    "has-pitch": "input",
    "name-unknown": "input",
    "select-all": "input",
    "process-selected": "button",
    "find-lyrics": "button",
    "stop-lookup": "button",
    "tonight-singer": "input",
    "tonight-fair": "input",
    "library-sort": "select",
  });
  page.el("name-unknown").checked = false; // a real checkbox starts unticked; the fake's starts ticked
  return page;
};
