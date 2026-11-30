// The stem mixer on the page: one row per stem with a mute (M) and a solo (S) button, and an audio element per kept
// stem that follows the backing track's clock. While any stem is muted or soloed the backing track (which already holds
// them all) goes quiet and the stems are heard in its place; with nothing chosen the song plays whole, as before.

import { followClock, type GuideFollower } from "./guide.js";
import type { Levels, Mixer } from "./mix.js";
import { keptStemUrl } from "./stem-options.js";
import { NO_STEM_CHOICE, isAudible, isMixing, toggleMute, toggleSolo, type StemState } from "./stem-mixer.js";

export interface StemRigOptions {
  /** Where the rows go, and the box that is shown while there is something to mix. */
  rows: HTMLElement;
  box: HTMLElement;
  /** The backing track's element: the clock the stems follow. */
  clock: HTMLMediaElement;
  /** Whether the song has separated vocals (the guide): they get a row too. */
  hasVocals: boolean;
  /** Makes an audio element for a stem. */
  createAudio(): HTMLMediaElement;
  /** Called after any change, so the page can bring the backing and guide levels into line. */
  onChange(): void;
}

export interface StemRig {
  /** The stems an option kept apart (a new option starts with nothing muted or soloed). */
  setStems(songId: string, option: string, names: readonly string[]): void;
  state(): StemState;
  /** The backing and guide levels to use: the sliders', or while mixing stems, silence and the vocals' own state. */
  effective(levels: Levels): Levels;
  /** Route the stems through the mixer once it exists (the first press of Play). */
  attach(mixer: Mixer): void;
}

const VOCALS = "vocals";

/** One kept stem: its element for good (an element joins the mixer once), and what follows the clock for this option. */
interface KeptStem {
  element: HTMLMediaElement;
  follower: GuideFollower | null;
  setLevel: ((level: number) => void) | null;
}

const labelOf = (name: string): string => name.charAt(0).toUpperCase() + name.slice(1);

export function createStemRig(options: StemRigOptions): StemRig {
  const { rows, box, clock, hasVocals, createAudio, onChange } = options;
  const kept = new Map<string, KeptStem>();
  let names: readonly string[] = [];
  let state: StemState = NO_STEM_CHOICE;
  let mixer: Mixer | null = null;

  /** Join the mixer, if there is one and the stem has not yet; true when it just did (at the right level). */
  const attachOne = (stem: KeptStem, audible: boolean): boolean => {
    if (stem.setLevel || !mixer) return false;
    stem.setLevel = mixer.addSource(stem.element, audible ? 1 : 0);
    return true;
  };

  /** Bring the stems, the buttons and (through onChange) the page's levels into line with the choice. */
  const refresh = (): void => {
    const mixing = isMixing(state);
    for (const [name, stem] of kept) {
      const heard = names.includes(name) && mixing && isAudible(state, name);
      const joined = attachOne(stem, heard);
      stem.follower?.setActive(heard);
      if (!joined) stem.setLevel?.(heard ? 1 : 0);
    }
    for (const button of rows.querySelectorAll<HTMLElement>("button[data-stem]")) {
      const stem = button.dataset["stem"] ?? "";
      const pressed = (button.dataset["action"] === "mute" ? state.muted : state.solo).includes(stem);
      button.setAttribute("aria-pressed", String(pressed));
    }
    onChange();
  };

  const row = (name: string): HTMLElement => {
    const el = document.createElement("span");
    el.className = "stem";
    const label = document.createElement("span");
    label.textContent = labelOf(name);
    el.append(label);
    for (const [action, text, change] of [
      ["mute", "M", toggleMute],
      ["solo", "S", toggleSolo],
    ] as const) {
      const button = document.createElement("button");
      button.className = `stem-${action}`;
      button.dataset["stem"] = name;
      button.dataset["action"] = action;
      button.textContent = text;
      button.title = `${action === "mute" ? "Mute" : "Solo"} the ${name}`;
      button.setAttribute("aria-label", `${action === "mute" ? "Mute" : "Solo"} ${name}`);
      button.setAttribute("aria-pressed", "false");
      button.onclick = () => {
        state = change(state, name);
        refresh();
      };
      el.append(button);
    }
    return el;
  };

  return {
    setStems(songId, option, stems) {
      names = stems;
      state = NO_STEM_CHOICE;
      for (const stem of kept.values()) {
        stem.follower?.detach();
        stem.follower = null;
      }
      for (const name of stems) {
        let stem = kept.get(name);
        if (!stem) {
          stem = { element: createAudio(), follower: null, setLevel: null };
          kept.set(name, stem);
        }
        stem.element.src = keptStemUrl(songId, option, name);
        stem.follower = followClock(clock, stem.element, false);
      }
      rows.replaceChildren(...[...(hasVocals && stems.length > 0 ? [VOCALS] : []), ...stems].map(row));
      box.hidden = stems.length === 0;
      refresh();
    },
    state: () => state,
    effective(levels) {
      if (!isMixing(state)) return levels;
      return { ...levels, music: 0, guide: hasVocals && isAudible(state, VOCALS) ? 1 : 0 };
    },
    attach(next) {
      mixer = next;
      refresh();
    },
  };
}
