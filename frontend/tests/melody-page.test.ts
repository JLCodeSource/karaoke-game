import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { melodyWorld } from "./fake-melody.ts";
import { reply } from "./helpers.ts";
import type { Note } from "../js/types.js";

const world = melodyWorld();
const { page, ctx, frames, resize, storage } = world;
storage.setItem("apiKey", "remembered");

const notes: Note[] = [
  { pitch: 57, start: 0.5, duration: 2 },
  { pitch: 62, start: 3, duration: 3 }, // the vocal sings 57 here: a suspect
  { pitch: 57, start: 20, duration: 3 },
];
const SR = 8000;
const calls: { url: string; method: string; body: unknown; key: unknown }[] = [];
let putStatus = 200;
let deleteStatus = 200;
let edited: Note[] | null = null;
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  const method = init?.method ?? "GET";
  calls.push({ url, method, body: init?.body, key: (init?.headers as Record<string, string> | undefined)?.["X-API-Key"] });
  if (url === "/songs/song%201") return reply({ title: "Invented", artist: "Nobody", vocal_audio_url: "/vocal.wav" });
  if (url === "/vocal.wav") return { ok: true, arrayBuffer: async () => new ArrayBuffer(8) } as unknown as Response;
  if (url === "/api/v1/songs/song%201/melody") {
    if (method === "PUT") return reply({}, { status: putStatus });
    if (method === "DELETE") return reply({}, { status: deleteStatus });
    return reply({ original: notes, edited });
  }
  throw new Error(`unexpected ${url}`);
});
setGlobal("AudioContext", class {
  decodeAudioData = async () => {
    const left = new Float32Array(SR * 25);
    for (let i = 0; i < left.length; i++) left[i] = 0.5 * Math.sin((2 * Math.PI * 220 * i) / SR); // 220 Hz = MIDI 57
    return { length: left.length, numberOfChannels: 2, sampleRate: SR, getChannelData: (c: number) => (c === 0 ? left : new Float32Array(left.length)) };
  };
  close() {}
});

await import("../js/melody-page.js");
// the page listens to the whole vocal first (real pitch detection): wait for its verdict
for (let i = 0; i < 2000 && !/doubtful/.test(page.el("status").textContent); i++) await settle(1);

const el = page.el;
const key = (k: string, extra: object = {}) => el("roll").fire("keydown", { key: k, ...extra });
const click = (x: number, y: number) => el("roll").fire("click", { clientX: x, clientY: y });
const clickNote = (i: number) => click(((notes[i]?.start ?? 0) + 0.2) * 50, 240 - ((notes[i]?.pitch ?? 0) - 53.5) * 20);

test("loading shows the title, the remembered key, the vocal and which notes look doubtful", () => {
  assert.equal(el("title").textContent, "Invented - Nobody");
  assert.equal(el("back").href, "player.html?id=song%201");
  assert.equal(el("compare").href, "lab.html?id=song%201");
  assert.equal(el("lyrics").href, "lyrics.html?id=song%201", "a host fixes the words on the lyrics page");
  assert.equal(el("api-key").value, "remembered");
  assert.equal(el("revert").hidden, true);
  assert.equal(el("vocal").src, "/vocal.wav");
  assert.equal(el("status").textContent, "1 of 3 notes look doubtful. Click one to check it.");
  assert.equal(el("position").max, "11");
  assert.equal(el("where").textContent, "0.0-12.0 s of 23 s");
  assert.equal(el("roll").width, 1200);
  assert.equal(el("next-suspect").textContent, "Next suspect (1)");
  assert.equal(el("next-suspect").disabled, false);
  for (const id of ["listen", "down", "up", "delete", "undo", "save"]) assert.equal(el(id).disabled, true, id);
  assert.ok(ctx.texts.includes("C4"), "octave labels are drawn");
  assert.ok(ctx.strokes >= 1, "the suspect is outlined");
  // dashed, so it reads apart from the selection's solid outline without its amber (design audit N2)
  assert.ok(ctx.dashes.some((d) => Array.isArray(d) && d.length > 0), "the suspect's outline is dashed");
});

test("clicking a note selects it and enables its buttons; clicking nothing deselects", async () => {
  await clickNote(0);
  assert.equal(el("roll").focused, 1);
  assert.equal(el("listen").disabled, false);
  assert.equal(el("delete").disabled, false);
  await click(590, 5); // no note there
  assert.equal(el("delete").disabled, true);
});

// Design audit N2, WCAG 1.4.1: the selection was told from the other notes by its pink alone
test("the selected note is outlined in the ink colour, not told apart by colour alone", async () => {
  const from = ctx.outlines.length;
  await clickNote(0);
  assert.ok(ctx.outlines.slice(from).includes("#f4f1ff"), `outlines drawn: ${ctx.outlines.slice(from).join(", ")}`);
  await click(590, 5); // leave nothing selected for the tests after
});

test("the arrow keys move the note (shift: an octave), Delete removes, Ctrl+Z undoes, other keys are left alone", async () => {
  await clickNote(0);
  let event = await key("ArrowUp");
  assert.equal(event.defaultPrevented, true);
  assert.equal(el("undo").disabled, false);
  assert.equal(el("save").disabled, false);
  await key("ArrowDown", { shiftKey: true });
  await key("ArrowDown");
  await key("z", { ctrlKey: true });
  await key("z", { metaKey: true });
  await key("z", { metaKey: true });
  assert.equal(el("undo").disabled, true);
  assert.equal(el("save").disabled, true); // back to where it started
  await key("Delete");
  assert.equal(el("undo").disabled, false);
  await key("z", { ctrlKey: true });
  await clickNote(0);
  await key("Backspace");
  await key("z", { ctrlKey: true });
  event = await key("z");
  assert.equal(event.defaultPrevented, false);
  event = await key("x");
  assert.equal(event.defaultPrevented, false);
});

test("the buttons do what the keys do", async () => {
  await clickNote(0);
  await el("up").fire("click");
  await el("down").fire("click");
  await el("down").fire("click");
  assert.equal(el("undo").disabled, false);
  await el("undo").fire("click");
  await el("undo").fire("click");
  await el("undo").fire("click");
  await el("delete").fire("click");
  await el("undo").fire("click");
  assert.equal(el("save").disabled, true);
});

test("Listen plays from half a second before the note until half a second after it", async () => {
  await clickNote(1);
  const vocal = el("vocal");
  frames.length = 0;
  await el("listen").fire("click");
  assert.equal(vocal.currentTime, 2.5);
  assert.equal(vocal.played >= 1, true);
  assert.equal(frames.length, 1);
  vocal.currentTime = 4; // still inside: it keeps going, and the playhead is drawn
  const before = ctx.rects.length;
  frames.shift()?.();
  assert.equal(frames.length, 1);
  assert.ok(ctx.rects.slice(before).some((r) => r[0] === "#fbbf24"));
  vocal.currentTime = 6.6;
  frames.shift()?.();
  assert.equal(vocal.paused, true);
  assert.equal(frames.length, 0);
  await clickNote(0);
  await key(" "); // space listens too
  assert.equal(vocal.currentTime, 0);
  frames.length = 0;
  await click(590, 5);
  await key(" "); // nothing selected: nothing happens
  assert.equal(frames.length, 0);
});

test("Next suspect jumps to it and scrolls so it sits a third in; it wraps round", async () => {
  await el("next-suspect").fire("click");
  assert.equal(el("delete").disabled, false);
  assert.equal(el("position").value, "0");
  await el("next-suspect").fire("click"); // the same one again
  assert.equal(el("delete").disabled, false);
});

test("the slider scrolls the view, within the song", async () => {
  el("position").value = "50";
  await el("position").fire("input");
  assert.equal(el("position").value, "11");
  assert.equal(el("where").textContent, "11.0-23.0 s of 23 s");
  el("position").value = "-4";
  await el("position").fire("input");
  assert.equal(el("position").value, "0");
});

test("resizing the window resizes the canvas and redraws", async () => {
  el("roll").clientWidth = 300;
  resize[0]?.();
  assert.equal(el("roll").width, 600);
});

test("saving needs the key; the server's refusals are explained; success makes it the new starting point", async () => {
  await clickNote(0);
  await key("ArrowUp");
  el("api-key").value = "  ";
  await el("save").fire("click");
  assert.equal(el("status").textContent, "Enter the game's API key to save.");
  el("api-key").value = " k1 ";
  putStatus = 401;
  await el("save").fire("click");
  assert.equal(el("status").textContent, "That API key was not accepted.");
  putStatus = 500;
  await el("save").fire("click");
  assert.equal(el("status").textContent, "Could not save (500).");
  putStatus = 200;
  await el("save").fire("click");
  await settle();
  const put = calls.filter((c) => c.method === "PUT").at(-1);
  assert.equal(put?.key, "k1");
  assert.deepEqual(JSON.parse(String(put?.body)), { notes: [{ pitch: 58, start: 0.5, duration: 2 }, notes[1], notes[2]] });
  assert.equal(storage.getItem("apiKey"), "k1");
  assert.equal(el("revert").hidden, false);
  assert.equal(el("status").textContent, "Saved: the player now scores against these notes.");
  assert.equal(el("save").disabled, true);
  assert.equal(el("undo").disabled, true);
});

test("reverting needs the key too, then fetches the original notes again", async () => {
  deleteStatus = 401;
  await el("revert").fire("click");
  assert.equal(el("status").textContent, "Enter the game's API key to revert.");
  deleteStatus = 500;
  await el("revert").fire("click");
  assert.equal(el("status").textContent, "Could not revert (500).");
  deleteStatus = 200;
  await el("revert").fire("click");
  await settle();
  assert.equal(el("status").textContent, "Back to the notes as they were extracted.");
  assert.equal(el("revert").hidden, true);
  assert.equal(calls.filter((c) => c.method === "DELETE").at(-1)?.key, "k1");
});

test("Next suspect does nothing once no note looks doubtful", async () => {
  el("position").value = "0";
  await el("position").fire("input");
  el("roll").clientWidth = 600; // the resize test narrowed it
  await clickNote(1);
  await key("Delete");
  assert.equal(el("next-suspect").disabled, true);
  assert.equal(el("next-suspect").textContent, "No suspects");
  await el("next-suspect").fire("click");
});
