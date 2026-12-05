// The fixtures every workflow test uses: import { test, expect } from "../harness/fixtures.mjs".
//
//   open(role, { allow, mic })  a new browser context and page for one device: "tv" (1920x1080), "tv-hd" (1280x720) and
//                          "tv-small" (800x600), both sharp enough to read a QR code from, "phone" and "remote" (mobile,
//                          touch) or "host" (a desktop). Each device is its own context: its own cookies, as
//                          separate people are. Every page fails the test on a console error, an uncaught error, a CSP
//                          violation or a 4xx/5xx response, unless a regexp in `allow` matches the report. `mic`
//                          ({pitch, start, duration} notes) is what its fake microphone sings, from a browser of its
//                          own; the default is the TUNE.
//   seed.song(title, notes)  a song made of synthesised audio (`notes`, default the TUNE, sung), uploaded through the API and processed by the real
//                          pipeline; the same title gives the same song for the whole run (source_ref)
//   seed.account(context)  a new player account, signed in in that context
//   seed.host(context)     signs that context in as the stack's host (E2E_HOST_*, made by scripts/e2e_host.py), with a
//                          fresh authenticator code: a host may move or remove anyone's turn
//   processed(request, id)  waits for the pipeline to finish with a song, as after a reprocessing (imported, not a fixture)
//
// Traces, screenshots and videos of a failed test are kept in frontend/e2e-results/artifacts (playwright.config.mjs).
import { test as base, expect } from "@playwright/test";
import { createHash, randomBytes } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { sungWav, TUNE } from "./wav.mjs";
import { freshCode } from "./totp.mjs";

/** Each role's screen, as the person holding it sees it. */
export const DEVICES = {
  tv: { viewport: { width: 1920, height: 1080 } },
  "tv-hd": { viewport: { width: 1280, height: 720 }, deviceScaleFactor: 2 }, // 2: a QR code is read from sharp pixels
  "tv-small": { viewport: { width: 800, height: 600 }, deviceScaleFactor: 2 },
  phone: { viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, isMobile: true, hasTouch: true },
  remote: { viewport: { width: 375, height: 812 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true },
  host: { viewport: { width: 1440, height: 900 } },
};

/** For `open`'s `allow`: a signed-out page asks who is signed in (GET /api/v1/me), and is told nobody is (401). */
export const SIGNED_OUT = [/^401 GET \/api\/v1\/me$/, /status of 401/];

/** Reports Chrome gives the console when the page policy blocks something, made explicit (the event says what and where). */
const reportCspViolations = () => document.addEventListener("securitypolicyviolation", (e) => console.error(`CSP violation: ${e.violatedDirective} blocked ${e.blockedURI || "inline"} at ${e.sourceFile}:${e.lineNumber}`));

/** Collect what a page does wrong into `errors`, as "<role>: <what>", skipping reports `allow` matches. */
export function watch(page, role, errors, allow = []) {
  const report = (what) => allow.some((re) => re.test(what)) || errors.push(`${role}: ${what}`);
  page.on("pageerror", (e) => report(`uncaught ${e.message}`));
  page.on("console", (m) => m.type() === "error" && report(`console ${m.text()}`));
  page.on("response", (r) => r.status() >= 400 && report(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`));
}

const API_KEY = process.env.KARAOKE_API_KEY || "e2e-api-key";
const TIMEOUT = Number(process.env.E2E_SONG_TIMEOUT_MS || 12 * 60_000);
const slug = (text) => text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

/**
 * A song's audio: `notes` sung, at least 7 s, with no backing. A synthesised backing is one steady pitch that separation cannot
 * tell from a voice: it bled into the vocal stem, and the notes extracted from it put a phantom note in every gap.
 */
const songAudio = (notes) => sungWav(notes, Math.max(7, ...notes.map((n) => n.start + n.duration + 1)), 16000);

async function uploadSong(request, title, notes) {
  const lyrics = notes.map((n, i) => ({ text: `la${i + 1}`, start: n.start, duration: n.duration }));
  const res = await request.post("/api/v1/songs", {
    headers: { "X-API-Key": API_KEY },
    multipart: {
      manifest: { name: "manifest.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify({ title, artist: "E2E Synth", quality: "fast" })) },
      audio: { name: "song.wav", mimeType: "audio/wav", buffer: songAudio(notes) },
      lyrics: { name: "lyrics.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(lyrics)) },
      source_ref: `e2e:${slug(title)}`,
    },
  });
  expect(res.status(), `upload of ${title}: ${await res.text()}`).toBeLessThan(300);
  const { song_id: id } = await res.json();
  await processed(request, id, title);
  return id;
}

/** Wait until the pipeline has finished with song `id` (`title` names it in the failure), after an upload or a
 * reprocessing; a song the pipeline gave up on fails at once. */
export function processed(request, id, title = id) {
  return expect.poll(async () => {
    const status = (await (await request.get(`/songs/${id}/status`)).json()).status;
    if (status === "failed") throw new Error(`${title} failed in the pipeline`);
    return status;
  }, { message: `${title} should finish processing`, timeout: TIMEOUT, intervals: [2000] }).toBe("completed");
}

export const test = base.extend({
  // worker-scoped: one upload per title for the whole run, whichever tests ask for it
  songs: [async ({ playwright }, use, workerInfo) => {
    const request = await playwright.request.newContext({ baseURL: workerInfo.project.use.baseURL });
    const made = new Map();
    await use({ get: (title, notes) => made.get(title) ?? made.set(title, uploadSong(request, title, notes)).get(title) });
    await request.dispose();
  }, { scope: "worker" }],

  seed: async ({ songs }, use) => {
    await use({
      song: (title, notes = TUNE) => songs.get(title, notes),
      account: async (context, name = "Singer") => {
        const account = { name: `${name} ${randomBytes(3).toString("hex")}`, password: randomBytes(12).toString("hex") };
        const res = await context.request.post("/api/v1/players", { data: account });
        expect(res.status(), `sign-up of ${account.name}: ${await res.text()}`).toBe(201);
        return account;
      },
      host: async (context) => {
        const { E2E_HOST_NAME: name, E2E_HOST_PASSWORD: password, E2E_HOST_TOTP: secret } = process.env;
        if (!name || !password || !secret) throw new Error("no seeded host: scripts/e2e_host.py sets E2E_HOST_NAME, E2E_HOST_PASSWORD and E2E_HOST_TOTP");
        const res = await context.request.post("/api/v1/sessions", { data: { name, password, code: await freshCode(secret) } });
        expect(res.status(), `host sign-in: ${await res.text()}`).toBe(200);
        return { name };
      },
    });
  },

  open: async ({ browser, playwright, launchOptions, baseURL }, use, testInfo) => {
    const errors = [], contexts = [], singers = new Map(); // a browser per microphone tune: Chrome reads it at launch
    /** The browser whose fake microphone sings `notes` (the configured one sings the TUNE). */
    const singing = async (notes) => {
      if (!notes) return browser;
      const wav = sungWav(notes, Math.max(...notes.map((n) => n.start + n.duration)) + 1);
      const key = createHash("sha256").update(wav).digest("hex").slice(0, 12);
      if (!singers.has(key)) {
        const file = path.join(path.dirname(testInfo.project.outputDir), `mic-${key}.wav`); // beside the artifacts
        fs.writeFileSync(file, wav);
        const args = launchOptions.args.filter((a) => !a.startsWith("--use-file-for-fake-audio-capture="));
        singers.set(key, playwright.chromium.launch({ ...launchOptions, args: [...args, `--use-file-for-fake-audio-capture=${file}`] }));
      }
      return singers.get(key);
    };
    await use(async (role, { allow = [], mic } = {}) => {
      const device = DEVICES[role];
      if (!device) throw new Error(`no device "${role}": one of ${Object.keys(DEVICES).join(", ")}`);
      const context = await (await singing(mic)).newContext({ ...device, baseURL, permissions: ["microphone", "camera"] });
      contexts.push(context);
      await context.addInitScript(reportCspViolations);
      const page = await context.newPage();
      watch(page, role, errors, allow);
      return { context, page };
    });
    for (const context of contexts) await context.close();
    for (const launched of singers.values()) await (await launched).close();
    expect(errors, "pages reported errors").toEqual([]);
  },
});

export { expect };
