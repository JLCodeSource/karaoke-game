// Which microphone this phone sings into, and the phone page's list of them.
import { describeError } from "./errors.js";
import { readText, writeText } from "./number-storage.js";
/** The sound as the microphone hears it: the browser's call processing bends a sung pitch. */
export const RAW_AUDIO = { echoCancellation: false, noiseSuppression: false, autoGainControl: false };
/** How good each kind of plugged-in mic is to sing into, best first. A Bluetooth headset's mic records at call quality,
 * so a clip mic or a wired headset beats it. Android's "Headset earpiece" is the phone's own, and matches none. */
const KINDS = [/usb|wireless|lavalier/i, /wired|external/i, /bluetooth/i];
/** The microphones among the browser's devices; its "default" entry only repeats one of them. */
export function listMics(devices) {
    return devices
        .filter((d) => d.kind === "audioinput" && d.deviceId && d.deviceId !== "default")
        .map((d, index) => ({ id: d.deviceId, label: d.label || `Microphone ${index + 1}` }));
}
/** The id of the microphone to use, or null to leave the browser's choice. */
export function chooseMic(mics, saved) {
    if (saved && mics.some((mic) => mic.id === saved))
        return saved;
    for (const kind of KINDS) {
        const found = mics.find((mic) => kind.test(mic.label));
        if (found)
            return found.id;
    }
    return null;
}
const CHOICE_KEY = "phone-mic";
/** Show the microphones, switch to the one to use and follow what is plugged in; returns how to put the list away. */
export function startMicPicker({ mediaDevices, stream, use, box, select, note, onSwitched, storage = globalThis.localStorage }) {
    let stopped = false;
    let mics = [];
    const inUse = () => stream.getAudioTracks()[0]?.getSettings?.().deviceId ?? null;
    const say = (text) => {
        note.hidden = text === null;
        note.textContent = text ?? "";
    };
    /** Switch to this mic; whether it now is the one in use. */
    const switchTo = async (id) => {
        try {
            await use(id);
        }
        catch (e) {
            say(`Could not use that microphone: ${describeError(e)}`);
            return false;
        }
        if (!stopped)
            onSwitched();
        return true;
    };
    const show = () => {
        select.replaceChildren(...mics.map(({ id, label }) => {
            const option = document.createElement("option");
            option.value = id;
            option.textContent = label;
            return option;
        }));
        select.value = inUse() ?? "";
        box.hidden = mics.length === 0;
    };
    /** List what is plugged in and switch if another mic is the one to use; `announce` says so (not on the first look). */
    const refresh = async (announce) => {
        mics = listMics(await mediaDevices.enumerateDevices());
        const current = inUse();
        const gone = current !== null && current !== "default" && !mics.some((mic) => mic.id === current);
        const id = chooseMic(mics, readText(CHOICE_KEY, storage)) ?? (gone ? mics[0]?.id : undefined);
        if (stopped)
            return;
        say(null);
        if (id && id !== current && (await switchTo(id)) && announce)
            say(`Microphone changed: now using ${mics.find((mic) => mic.id === id)?.label}.`);
        if (!stopped)
            show();
    };
    let busy = refresh(false); // one change at a time: plugging in can report several
    const queue = (next) => {
        busy = busy.then(next);
    };
    const plugged = () => queue(() => refresh(true));
    mediaDevices.addEventListener("devicechange", plugged);
    select.onchange = () => queue(async () => {
        say(null);
        if (await switchTo(select.value))
            writeText(CHOICE_KEY, select.value, storage);
        show();
    });
    return () => {
        stopped = true;
        box.hidden = true;
        say(null);
        mediaDevices.removeEventListener("devicechange", plugged);
    };
}
