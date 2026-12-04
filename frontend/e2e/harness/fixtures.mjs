// The fixtures every workflow test uses: import { test, expect } from "../harness/fixtures.mjs".
//
//   open(role, { allow })  a new browser context and page for one device: "tv" (1920x1080), "phone" and "remote"
//                          (mobile, touch) or "host" (a desktop). Each device is its own context: its own cookies, as
//                          separate people are. Every page fails the test on a console error, an uncaught error, a CSP
//                          violation or a 4xx/5xx response, unless a regexp in `allow` matches the report.
//   seed.song(title)       a song made of synthesised audio, uploaded through the API and processed by the real
//                          pipeline; the same title gives the same song for the whole run (source_ref)
//   seed.account(context)  a new player account, signed in in that context
//
// Traces, screenshots and videos of a failed test are kept in frontend/e2e-results/artifacts (playwright.config.mjs).
import { test as base, expect } from "@playwright/test";
import { randomBytes } from "node:crypto";
import { sineWav, sungWav, TUNE, wavOf } from "./wav.mjs";

/** Each role's screen, as the person holding it sees it. */
export const DEVICES = {
  tv: { viewport: { width: 1920, height: 1080 } },
  phone: { viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, isMobile: true, hasTouch: true },
  remote: { viewport: { width: 375, height: 812 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true },
  host: { viewport: { width: 1440, height: 900 } },
};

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

/** A song's audio: the fake microphone's tune sung over a quiet sine backing, 7 s. */
function songAudio() {
  const voice = sungWav(TUNE, 7, 16000), backing = sineWav(7, 110, 16000);
  return wavOf((t) => {
    const i = 44 + Math.floor(t * 16000) * 2;
    return (voice.readInt16LE(i) + backing.readInt16LE(i)) / 32767;
  }, 7, 16000);
}

async function uploadSong(request, title) {
  const lyrics = TUNE.map((n, i) => ({ text: `la${i + 1}`, start: n.start, duration: n.duration }));
  const res = await request.post("/api/v1/songs", {
    headers: { "X-API-Key": API_KEY },
    multipart: {
      manifest: { name: "manifest.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify({ title, artist: "E2E Synth", quality: "fast" })) },
      audio: { name: "song.wav", mimeType: "audio/wav", buffer: songAudio() },
      lyrics: { name: "lyrics.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(lyrics)) },
      source_ref: `e2e:${slug(title)}`,
    },
  });
  expect(res.status(), `upload of ${title}: ${await res.text()}`).toBeLessThan(300);
  const { song_id: id } = await res.json();
  await expect.poll(async () => {
    const status = (await (await request.get(`/songs/${id}/status`)).json()).status;
    if (status === "failed") throw new Error(`${title} failed in the pipeline`);
    return status;
  }, { message: `${title} should finish processing`, timeout: TIMEOUT, intervals: [2000] }).toBe("completed");
  return id;
}

export const test = base.extend({
  // worker-scoped: one upload per title for the whole run, whichever tests ask for it
  songs: [async ({ playwright }, use, workerInfo) => {
    const request = await playwright.request.newContext({ baseURL: workerInfo.project.use.baseURL });
    const made = new Map();
    await use({ get: (title) => made.get(title) ?? made.set(title, uploadSong(request, title)).get(title) });
    await request.dispose();
  }, { scope: "worker" }],

  seed: async ({ songs }, use) => {
    await use({
      song: (title) => songs.get(title),
      account: async (context, name = "Singer") => {
        const account = { name: `${name} ${randomBytes(3).toString("hex")}`, password: randomBytes(12).toString("hex") };
        const res = await context.request.post("/api/v1/players", { data: account });
        expect(res.status(), `sign-up of ${account.name}: ${await res.text()}`).toBe(201);
        return account;
      },
    });
  },

  open: async ({ browser, baseURL }, use) => {
    const errors = [], contexts = [];
    await use(async (role, { allow = [] } = {}) => {
      const device = DEVICES[role];
      if (!device) throw new Error(`no device "${role}": one of ${Object.keys(DEVICES).join(", ")}`);
      const context = await browser.newContext({ ...device, baseURL, permissions: ["microphone", "camera"] });
      contexts.push(context);
      await context.addInitScript(reportCspViolations);
      const page = await context.newPage();
      watch(page, role, errors, allow);
      return { context, page };
    });
    for (const context of contexts) await context.close();
    expect(errors, "pages reported errors").toEqual([]);
  },
});

export { expect };
