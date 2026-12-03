// Playwright Test for the multi-browser workflow tests (frontend/e2e/specs), against a real compose stack.
// scripts/e2e-browser.sh runs it; scripts/test-changed.sh's e2e step brings the stack up first and down after.
//   E2E_API_URL  where the stack's karaoke-app is (the player and the API), e.g. http://localhost:8000
//   KARAOKE_API_KEY  the stack's API key, for seeding songs
//   PLAYWRIGHT_CHANNEL=chrome  the installed Chrome instead of Playwright's own build
import { defineConfig } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { sungWav, TUNE } from "./harness/wav.mjs";

const here = path.dirname(new URL(import.meta.url).pathname);
const results = path.join(here, "..", "e2e-results"); // git-ignored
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
  timeout: 15 * 60_000, // the first test may wait for a seeded song to go through separation on the CPU
  expect: { timeout: 15_000 },
  reporter: [["list"], ["html", { outputFolder: path.join(results, "report"), open: "never" }]],
  use: {
    baseURL: process.env.E2E_API_URL || "http://localhost:8000",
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
