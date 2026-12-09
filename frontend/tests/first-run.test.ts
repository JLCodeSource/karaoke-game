// The first-run guide's logic: which step a fresh install is at, and whether the library shows the guide's banner.
import { test } from "node:test";
import assert from "node:assert/strict";
import { firstRunStep, getFirstRun, needsGuide, signInPrompt, type FirstRun } from "../js/first-run.ts";
import { reply } from "./helpers.ts";

const state = (host_exists: boolean, music_mounted: boolean, folders_chosen: boolean): FirstRun => ({ host_exists, music_mounted, folders_chosen });

test("with no host the guide starts at creating the first host, whoever is looking", () => {
  assert.equal(firstRunStep(state(false, true, false), false), "host");
  assert.equal(firstRunStep(state(false, false, false), true), "host");
});

test("a host exists but this browser is not signed in as one: sign in", () => {
  assert.equal(firstRunStep(state(true, true, false), false), "sign-in");
});

test("a signed-in host with nothing mounted is told what to set in .env", () => {
  assert.equal(firstRunStep(state(true, false, false), true), "mount");
});

test("a signed-in host with music mounted and no folder chosen picks folders", () => {
  assert.equal(firstRunStep(state(true, true, false), true), "pick");
});

test("once folders are chosen the next step is choosing songs in the library", () => {
  assert.equal(firstRunStep(state(true, true, true), true), "songs");
  assert.equal(firstRunStep(state(true, true, true), false), "songs");
});

test("the banner shows for a fresh install and for a mounted music folder nobody chose folders in", () => {
  assert.equal(needsGuide(state(false, false, false)), true);
  assert.equal(needsGuide(state(false, true, false)), true);
  assert.equal(needsGuide(state(true, true, false)), true);
});

test("an existing install never sees the banner: folders chosen, or a host and upload only", () => {
  assert.equal(needsGuide(state(true, true, true)), false);
  assert.equal(needsGuide(state(true, false, true)), false);
  assert.equal(needsGuide(state(true, false, false)), false);
});

test("getFirstRun reads the server's answer, and says so when it could not", async () => {
  const urls: string[] = [];
  const fetchImpl = (async (url: string) => {
    urls.push(url);
    return reply(state(false, true, false));
  }) as unknown as typeof fetch;
  assert.deepEqual(await getFirstRun("", fetchImpl), state(false, true, false));
  assert.deepEqual(urls, ["/api/v1/first-run"]);
  const failing = (async () => reply({}, { status: 500 })) as unknown as typeof fetch;
  await assert.rejects(getFirstRun("", failing), /Could not read the first-run state \(500\)/);
});

test("a visitor who is not a host is told to sign in as one, or to start the guide while there is none", () => {
  assert.deepEqual(signInPrompt(true), { text: "Choosing folders is for hosts: sign in as a host to add, rescan or remove them.", label: "Sign in as a host", href: "account.html" });
  assert.deepEqual(signInPrompt(false), { text: "Nobody is a host yet, and choosing folders is for hosts: the setup guide shows how to make the first one.", label: "Get started", href: "welcome.html" });
});
