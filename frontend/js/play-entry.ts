// player.html's one script: it starts the party screen or the player (play-start.ts).
import { startPlaying } from "./play-start.js";

void startPlaying(location.search, document, (module) => import(module), window);
