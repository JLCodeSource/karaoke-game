// The home page's (the song library's) elements, for the page tests (the page module runs once per test file).
import { installPage } from "./fake-dom.ts";
import { FOLDER_IDS, FOLDER_TAGS } from "./fake-music.ts";

export const HOME_IDS = ["search", "tab-ready", "tab-pool", "queue", "queue-title", "queue-list", "view-panel", "pick-head", "has-lyrics", "has-pitch", "name-unknown", "status", "not-set", "library-table", "library-rows", "select-all", "process-selected", "lookup-bar", "find-lyrics", "stop-lookup", "lookup-status", "tonight-singer", "tonight-fair", "missing-bar", "find-missing", "cancel-missing", "resume-missing", "missing-status", "library-sort"];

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
    "find-missing": "button",
    "cancel-missing": "button",
    "resume-missing": "button",
    "tonight-singer": "input",
    "tonight-fair": "input",
    "library-sort": "select",
  });
  // a real checkbox starts unticked; the fake's starts ticked
  for (const id of ["has-lyrics", "has-pitch", "name-unknown", "select-all"]) page.el(id).checked = false;
  return page;
};
