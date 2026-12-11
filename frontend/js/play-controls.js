// What a playing page does with a control of the shared list (pure: the page's own actions are passed in). app.ts
// gives the actions; the TV page, and later the phone remote through it, send the controls.
import { JUMP_SECONDS } from "./jump.js";
const LEVEL_CHANNELS = { vocalsLevel: "guide", backingLevel: "music", voiceLevel: "monitor" };
/** Do what the control asks; false when it changed nothing, or is not the player's (the queue's next and skip). */
export function applyControl(page, { id, value }) {
    switch (id) {
        case "play":
        case "pause":
            if (page.playing() === (id === "play"))
                return false;
            page.togglePlay();
            return true;
        case "back5":
        case "forward5":
            page.jump(id === "back5" ? -JUMP_SECONDS : JUMP_SECONDS);
            return true;
        case "vocals":
            if (page.vocalsOn() === value)
                return false;
            page.toggleVocals();
            return true;
        case "vocalsLevel":
        case "backingLevel":
        case "voiceLevel":
            page.setLevel(LEVEL_CHANNELS[id], Number(value));
            return true;
        case "scene":
            return page.setScene(String(value));
        default:
            return false; // next and skip are the queue's
    }
}
