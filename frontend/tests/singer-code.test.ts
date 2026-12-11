// The TV's code for a named singer's phone (singer-code.ts).
import { test } from "node:test";
import assert from "node:assert/strict";
import { askForCode, singerNames, type CodeScreen } from "../js/singer-code.js";

test("the names to offer are the turns' singers, each once, in the order they sing", () => {
  assert.deepEqual(singerNames([{ singers: ["Ann", "Bob"] }, { singers: [] }, { singers: ["bob", "Cat"] }, { singers: ["Cat", "Dee"] }]), ["Ann", "Bob", "Cat", "Dee"]);
  assert.deepEqual(singerNames([{ singers: [] }]), []);
});

function screen() {
  const seen: string[] = [];
  const to: CodeScreen = {
    code: (code, singer) => seen.push(`code ${singer} ${code.joinUrl}`),
    problem: (text) => seen.push(`problem ${text}`),
  };
  return { seen, to };
}

test("the code asked for a singer is shown with their name", async () => {
  const { seen, to } = screen();
  await askForCode("Ann", async (singer) => ({ joinUrl: `https://x/phone.html#singer=${singer}`, qrSvg: "<svg/>" }), to);
  assert.deepEqual(seen, ["code Ann https://x/phone.html#singer=Ann"]);
});

test("a code that could not be made is said, with the singer's name", async () => {
  const { seen, to } = screen();
  await askForCode("Ann", async () => Promise.reject(new Error("No phone room yet")), to);
  assert.deepEqual(seen, ["problem Could not make a code for Ann: No phone room yet"]);
});
