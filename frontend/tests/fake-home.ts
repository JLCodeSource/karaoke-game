// The home page's (the song library's) elements, for the page tests (the page module runs once per test file).
import { installPage } from "./fake-dom.ts";

export const HOME_IDS = ["search", "where", "tab-ready", "tab-pool", "queue", "queue-title", "queue-list", "view-panel", "pick-head", "has-lyrics", "has-pitch", "status", "not-set", "library-table", "library-rows", "select-all", "process-selected", "import-key", "lookup-bar", "find-lyrics", "stop-lookup", "lookup-status"];

export const installHomePage = () =>
  installPage(HOME_IDS, {
    search: "input",
    where: "select",
    "tab-ready": "button",
    "tab-pool": "button",
    "queue-list": "ul",
    "has-lyrics": "input",
    "has-pitch": "input",
    "select-all": "input",
    "process-selected": "button",
    "import-key": "input",
    "find-lyrics": "button",
    "stop-lookup": "button",
  });
