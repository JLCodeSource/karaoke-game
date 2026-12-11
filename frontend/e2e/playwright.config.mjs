// Playwright Test for the multi-browser workflow tests (frontend/e2e/specs), against a real compose stack.
// scripts/e2e-browser.sh runs it; scripts/test-changed.sh's e2e step brings the stack up first and down after.
//   E2E_API_URL  where the stack's karaoke-app is (the player and the API); required: no default port to collide on
//   KARAOKE_API_KEY  the stack's API key, for seeding songs
//   PLAYWRIGHT_CHANNEL=chrome  the installed Chrome instead of Playwright's own build
import { defineConfig } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

const apiUrl = process.env.E2E_API_URL;
if (!apiUrl) throw new Error("E2E_API_URL is not set: point it at the e2e stack's karaoke-app (scripts/test-changed.sh sets it)");
import { sungWav, TUNE } from "./harness/wav.mjs";

const here = path.dirname(new URL(import.meta.url).pathname);
const results = path.join(here, "..", "e2e-results", process.env.E2E_SHARD ?? ""); // git-ignored; one folder per shard
// The fake microphone sings the seeded songs' tune: Chrome reads it from a file. Written next to (not inside) outputDir,
// which Playwright empties before a run.
const fakeMic = path.join(results, "fake-mic.wav");
fs.mkdirSync(results, { recursive: true });
fs.writeFileSync(fakeMic, sungWav(TUNE, 7));

export default defineConfig({
  testDir: path.join(here, "specs"),
  testMatch: /\.spec\.mjs$/,
  outputDir: path.join(results, "artifacts"),
  // One stack, shared state (a phone room is one TV's): tests run one at a time
  workers: 1,
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: 0,
  // Locally the 31 tests take about 12 minutes in all. A test that outlasts its limit fails by name; a run that outlasts
  // globalTimeout stops with the tests that finished reported (CI's job limit is 90 minutes, so a hang fails well inside it).
  // The tests that wait for a song to go through separation on the CPU set their own, longer, limit.
  timeout: 6 * 60_000,
  globalTimeout: 45 * 60_000,
  expect: { timeout: 15_000 },
  // list prints each test as it starts (in CI) and finishes, with its duration; github adds annotations on the run
  reporter: [
    ["list", { printSteps: !!process.env.CI }],
    ...(process.env.CI ? [["github"]] : []),
    ["html", { outputFolder: path.join(results, "report"), open: "never" }],
  ],
  use: {
    baseURL: apiUrl,
    actionTimeout: 30_000, // a click or fill that waits longer than this fails with the test's name
    navigationTimeout: 60_000,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
    launchOptions: {
      channel: process.env.PLAYWRIGHT_CHANNEL || undefined,
      args: [
        "--autoplay-policy=no-user-gesture-required",
        "--use-fake-device-for-media-stream",
        "--use-fake-ui-for-media-stream",
        `--use-file-for-fake-audio-capture=${fakeMic}`,
      ],
    },
  },
});
