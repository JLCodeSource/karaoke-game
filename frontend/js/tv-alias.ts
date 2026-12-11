// tv.html is the party screen's old address: on to player.html in party mode, with the query and hash it was opened with.
import { partyAddress } from "./play-mode.js";

location.replace(partyAddress(location.search, location.hash));
