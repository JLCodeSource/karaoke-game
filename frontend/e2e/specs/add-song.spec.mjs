// Adding a song on the add page (add.html), on the real pipeline: the host signs in, uploads a synthesised song with its
// lyrics, watches it go through separation, notes and lyrics, finds it in the catalog, and a player in another browser
// sings it and is scored. Then what the page says when an upload is refused (wrong type, unreadable, too long, a wrong
// key) and when processing fails.
import { randomBytes } from "node:crypto";
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";
import { held, oneNote, sungWav } from "../harness/wav.mjs";
import { sing } from "../harness/player.mjs";

const NOTES = oneNote(); // one pitch throughout, so a microphone holding it is in tune whenever it starts
const LYRICS = NOTES.map((n, i) => ({ text: `la${i + 1}`, start: n.start, duration: n.duration }));
const unique = (title) => `${title} ${randomBytes(3).toString("hex")}`;
const file = (name, mimeType, buffer) => ({ name, mimeType, buffer: Buffer.from(buffer) });
const wav = () => file("song.wav", "audio/wav", sungWav(NOTES, 7, 16000));
const json = (value) => file("lyrics.json", "application/json", JSON.stringify(value));

/** A WAV header (8 kHz, mono, 16-bit) declaring `seconds` of audio, followed by `actual` bytes of silence. */
function wavHeader(seconds, actual = 0) {
  const declared = Math.round(seconds * 8000) * 2;
  const head = Buffer.alloc(44);
  head.write("RIFF", 0); head.writeUInt32LE(36 + declared, 4); head.write("WAVE", 8);
  head.write("fmt ", 12); head.writeUInt32LE(16, 16); head.writeUInt16LE(1, 20); head.writeUInt16LE(1, 22);
  head.writeUInt32LE(8000, 24); head.writeUInt32LE(16000, 28); head.writeUInt16LE(2, 32); head.writeUInt16LE(16, 34);
  head.write("data", 36); head.writeUInt32LE(declared, 40);
  return Buffer.concat([head, Buffer.alloc(actual)]);
}

/** Fill the add page's form on `page` and press Upload. */
async function upload(page, { title, audio, lyrics, quality = "fast" }) {
  await page.locator("#title").fill(title);
  await page.locator("#artist").fill("E2E Synth");
  await page.locator("#audio").setInputFiles(audio);
  if (lyrics) await page.locator("#lyrics").setInputFiles(lyrics);
  await page.locator("#quality").selectOption(quality);
  await page.locator("#submit").click();
}

const stage = (page, label) => page.locator("#stages li", { hasText: label });

test("a host adds a song, watches it process, finds it in the catalog, and a player sings it", async ({ open, seed }) => {
  test.setTimeout(20 * 60_000); // separation on the CPU
  const host = await open("host");
  await seed.host(host.context);
  await host.page.goto("/add.html");
  await expect(host.page.locator("#host-note"), "a host uploads on their session: nothing to sign in for").toBeHidden();

  const title = unique("Added One Note");
  await upload(host.page, { title, audio: wav(), lyrics: json(LYRICS) });
  await expect(host.page.locator("#upload-label")).toHaveText("Uploaded. Processing...");
  for (const label of ["Separating vocals", "Finding the notes", "Lyrics"]) await expect(stage(host.page, label)).toBeVisible();
  await expect(host.page.locator("#done"), "the song should finish processing").toBeVisible({ timeout: 15 * 60_000 });
  await expect(host.page.locator("#upload-label")).toHaveText("Done.");
  for (const label of ["Separating vocals", "Finding the notes", "Lyrics"]) {
    await expect(stage(host.page, label)).toHaveText(`${label}: done`);
    await expect(stage(host.page, label)).toHaveClass("done");
  }
  const playLink = await host.page.locator("#play-link").getAttribute("href");
  const song = new URL(playLink, "http://x/").searchParams.get("id");
  expect(song, `the play link ${playLink} names the song`).toBeTruthy();

  // the catalog lists it, and a player in another browser picks it from there and sings it
  const player = await open("host", { mic: held() });
  await seed.account(player.context);
  await player.page.goto("/");
  await player.page.locator("#search").fill(title);
  const listed = player.page.locator("#library-rows tr", { hasText: title });
  await expect(listed).toHaveCount(1);
  await listed.getByRole("link", { name: "Sing now" }).click();
  await expect(player.page.locator("#player")).toBeVisible();
  await expect(player.page.locator("#title")).toContainText(title);
  const take = await sing(player.page);
  expect(take.final, "an in-tune take scores well").toBeGreaterThan(60);
  expect(take.saved).not.toBe("");
});

test("the add page says why an upload is refused", async ({ open, seed }) => {
  const refused = (status) => [new RegExp(`^${status} POST /api/v1/songs$`), new RegExp(`status of ${status}`)];
  const host = await open("host", { allow: [...refused(413), ...refused(415)] });
  await seed.host(host.context);
  await host.page.goto("/add.html");
  const error = host.page.locator("#error");

  // the wrong type is caught in the page, before anything is sent
  let posted = 0;
  host.page.on("request", (r) => r.method() === "POST" && new URL(r.url()).pathname === "/api/v1/songs" && (posted += 1));
  await upload(host.page, { title: unique("Wrong Type"), audio: file("notes.txt", "text/plain", "la la la") });
  await expect(error).toHaveText(/^Audio must be one of \.mp3, \.flac, \.wav, \.m4a, \.ogg\.$/);
  expect(posted, "a file of the wrong type is not uploaded").toBe(0);

  // a file named .wav that is not audio is refused by the server
  await upload(host.page, { title: unique("Not Audio"), audio: file("song.wav", "audio/wav", "this is not a wav file") });
  await expect(error).toHaveText("audio is not readable wav audio");

  // a file whose header declares more than the length limit (30 minutes) is refused without sending it all
  await upload(host.page, { title: unique("Too Long"), audio: file("song.wav", "audio/wav", wavHeader(31 * 60, 16000)) });
  await expect(error).toHaveText("audio is longer than the 30 minute limit");
  await expect(host.page.locator("#submit")).toBeEnabled();
});

test("without a host session the add page says to sign in as a host, and the server refuses the upload", async ({ open }) => {
  const { page } = await open("host", { allow: [...SIGNED_OUT, /^401 POST \/api\/v1\/songs$/] });
  await page.goto("/add.html");
  await expect(page.locator("#host-note")).toContainText("Sign in as a host to add a song.");
  await expect(page.locator("#host-note a")).toHaveAttribute("href", "account.html");
  await expect(page.locator("#api-key"), "no page asks for the API key").toHaveCount(0);
  await upload(page, { title: unique("No Host"), audio: wav() });
  await expect(page.locator("#error")).toHaveText("Sign in as a host to add a song.");
});

test("a song whose processing fails says so on the add page", async ({ open, seed }) => {
  test.setTimeout(10 * 60_000);
  const host = await open("host");
  await seed.host(host.context);
  await host.page.goto("/add.html");
  // a header that declares no audio at all: readable, within the limit, and nothing to separate
  await upload(host.page, { title: unique("Silent Header"), audio: file("song.wav", "audio/wav", wavHeader(0)) });
  await expect(host.page.locator("#upload-label")).toHaveText("Processing failed.", { timeout: 8 * 60_000 });
  await expect(host.page.locator("#stages li.failed").first()).toBeVisible();
  await expect(host.page.locator("#done")).toBeHidden();
});
