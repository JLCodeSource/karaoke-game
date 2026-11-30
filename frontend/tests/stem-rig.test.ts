import { test } from "node:test";
import assert from "node:assert/strict";
import { FakeElement, setGlobal } from "./fake-dom.ts";
import { FakeMedia } from "./helpers.ts";
import { createStemRig } from "../js/stem-rig.js";
import type { Levels, Mixer } from "../js/mix.js";

setGlobal("document", { createElement: (tag: string) => new FakeElement(tag) }); // the rig makes its rows with it

const asElement = (el: FakeElement): HTMLElement => el as unknown as HTMLElement;
const asMedia = (el: FakeMedia): HTMLMediaElement => el.element;

/** A rig on fake elements: the audio elements it makes, the levels its stems were given, and what changed. */
function setup(hasVocals = true) {
  const rows = new FakeElement("span");
  const box = new FakeElement("fieldset");
  box.hidden = true;
  const clock = Object.assign(new FakeMedia(), { src: "" });
  const made: (FakeMedia & { src: string })[] = [];
  let changes = 0;
  const rig = createStemRig({
    rows: asElement(rows),
    box: asElement(box),
    clock: asMedia(clock),
    hasVocals,
    createAudio: () => {
      const el = Object.assign(new FakeMedia(), { src: "" });
      made.push(el);
      return asMedia(el);
    },
    onChange: () => void changes++,
  });
  const button = (stem: string, kind: "mute" | "solo"): FakeElement => {
    const found = rows.querySelectorAll(`button.stem-${kind}[data-stem]`).find((b) => b.dataset["stem"] === stem);
    if (!found) throw new Error(`no ${kind} button for ${stem}`);
    return found;
  };
  return { rig, rows, box, clock, made, button, changes: () => changes };
}

const levels: Levels = { music: 0.7, guide: 0.4, monitor: 0.2 };

test("the box shows a row per stem, the vocals first, each with a mute and a solo button", () => {
  const { rig, box, rows } = setup();
  assert.equal(box.hidden, true);
  rig.setStems("s1", "stems6", ["drums", "bass"]);
  assert.equal(box.hidden, false);
  assert.deepEqual(
    rows.querySelectorAll(".stem").map((row) => row.querySelector("span")?.textContent),
    ["Vocals", "Drums", "Bass"],
  );
  assert.equal(rows.querySelectorAll("button").length, 6);
});

test("a song without separated vocals has no vocals row; an option that kept nothing hides the box", () => {
  const { rig, box, rows } = setup(false);
  rig.setStems("s1", "stems6", ["drums"]);
  assert.equal(rows.querySelectorAll(".stem").length, 1);
  rig.setStems("s1", "high", []);
  assert.equal(box.hidden, true);
  assert.equal(rows.querySelectorAll(".stem").length, 0);
});

test("each kept stem plays from the stems route of its option", () => {
  const { rig, made } = setup();
  rig.setStems("s1", "stems6", ["drums", "bass"]);
  assert.deepEqual(
    made.map((el) => el.src),
    ["/data/stems/s1/stems6/drums", "/data/stems/s1/stems6/bass"],
  );
});

test("until something is muted or soloed the levels are the sliders' and no stem plays", () => {
  const { rig, clock, made } = setup();
  rig.setStems("s1", "stems6", ["drums"]);
  assert.deepEqual(rig.effective(levels), levels);
  clock.paused = false;
  clock.emit("play");
  assert.equal(made[0]?.paused, true);
});

test("muting a stem silences the backing track and plays the other stems and the vocals", async () => {
  const { rig, button, clock, made, changes } = setup();
  rig.setStems("s1", "stems6", ["drums", "bass"]);
  clock.paused = false;
  const before = changes(); // choosing the stems told the page too
  await button("drums", "mute").fire("click");
  assert.equal(changes(), before + 1);
  assert.deepEqual(rig.state(), { muted: ["drums"], solo: [] });
  assert.deepEqual(rig.effective(levels), { music: 0, guide: 1, monitor: 0.2 });
  assert.equal(made[0]?.paused, true, "the muted drums are paused");
  assert.equal(made[1]?.paused, false, "the bass plays");
  assert.equal(button("drums", "mute").attributes["aria-pressed"], "true");
  assert.equal(button("bass", "mute").attributes["aria-pressed"], "false");
});

test("soloing the vocals silences every other stem", async () => {
  const { rig, button } = setup();
  rig.setStems("s1", "stems6", ["drums"]);
  await button("vocals", "solo").fire("click");
  assert.deepEqual(rig.effective(levels), { music: 0, guide: 1, monitor: 0.2 });
  await button("drums", "solo").fire("click");
  await button("vocals", "solo").fire("click");
  assert.deepEqual(rig.effective(levels), { music: 0, guide: 0, monitor: 0.2 }, "only the drums are heard");
  assert.equal(button("drums", "solo").attributes["aria-pressed"], "true");
});

test("clearing the last mute and solo gives the song back whole", async () => {
  const { rig, button, clock, made } = setup();
  rig.setStems("s1", "stems6", ["drums"]);
  clock.paused = false;
  await button("drums", "solo").fire("click");
  assert.equal(made[0]?.paused, false);
  await button("drums", "solo").fire("click");
  assert.deepEqual(rig.effective(levels), levels);
  assert.equal(made[0]?.paused, true);
});

test("another option's stems start with nothing muted or soloed", async () => {
  const { rig, button, made } = setup();
  rig.setStems("s1", "stems6", ["drums"]);
  await button("drums", "mute").fire("click");
  rig.setStems("s1", "other", ["drums", "bass"]);
  assert.deepEqual(rig.state(), { muted: [], solo: [] });
  assert.equal(made.length, 2, "the drums element is reused; only the bass is new");
  assert.equal(made[0]?.src, "/data/stems/s1/other/drums");
});

test("a stem that the new option did not keep stops", async () => {
  const { rig, button, clock, made } = setup();
  rig.setStems("s1", "stems6", ["drums", "bass"]);
  clock.paused = false;
  await button("drums", "solo").fire("click");
  rig.setStems("s1", "other", ["bass"]);
  assert.equal(made[0]?.paused, true);
});

test("stems join the mixer when it exists, heard at full level or not at all", async () => {
  const { rig, button } = setup();
  rig.setStems("s1", "stems6", ["drums", "bass"]);
  const added: { element: HTMLMediaElement; level: number; set: number[] }[] = [];
  const mixer = {
    addSource(element: HTMLMediaElement, level: number) {
      const entry = { element, level, set: [] as number[] };
      added.push(entry);
      return (next: number) => void entry.set.push(next);
    },
  } as unknown as Mixer;
  await button("drums", "mute").fire("click");
  rig.attach(mixer);
  assert.deepEqual(
    added.map((a) => a.level),
    [0, 1],
    "drums muted, bass heard",
  );
  await button("bass", "mute").fire("click");
  assert.deepEqual(added[1]?.set, [0]);
  rig.setStems("s1", "other", ["drums"]); // a stem that was added before is not added twice
  assert.equal(added.length, 2);
  rig.setStems("s1", "third", ["guitar"]); // a new one after attaching joins at once
  assert.equal(added.length, 3);
});
