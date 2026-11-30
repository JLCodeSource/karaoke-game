import { test } from "node:test";
import assert from "node:assert/strict";
import { describeOption, fetchStemOptions, keptStemUrl, keptStemsOf, stemUrls, switchStems } from "../js/stem-options.js";
import { FakeMedia, fetchStub, reply } from "./helpers.ts";

/** A fake media element that also keeps the source it is given. */
const media = (): FakeMedia & { src: string } => Object.assign(new FakeMedia(), { src: "" });

test("asks for the options a song has stems for", async () => {
  const urls: string[] = [];
  const fetchImpl = fetchStub((url) => (urls.push(url), reply({ active: "high", options: ["fast", "high"] })));
  assert.deepEqual(await fetchStemOptions("song/1", { fetchImpl }), { active: "high", options: ["fast", "high"] });
  assert.deepEqual(urls, ["/api/v1/songs/song%2F1/stems"]);
});

test("a song that cannot say what it has gets no choice", async () => {
  assert.equal(await fetchStemOptions("s", { fetchImpl: fetchStub(() => reply({}, { status: 404 })) }), null);
  assert.equal(
    await fetchStemOptions("s", {
      fetchImpl: async () => {
        throw new Error("offline");
      },
    }),
    null,
  );
});

test("the stems of one option are the data routes with ?option=", () => {
  assert.deepEqual(stemUrls("song/1", "melband"), {
    music: "/data/accompaniment/song%2F1?option=melband",
    guide: "/data/vocals/song%2F1?option=melband",
  });
  assert.deepEqual(stemUrls("s", "fast", "http://api"), { music: "http://api/data/accompaniment/s?option=fast", guide: "http://api/data/vocals/s?option=fast" });
});

test("option names in words", () => {
  assert.equal(describeOption("high"), "High");
  assert.equal(describeOption("supplied"), "Supplied with the song");
  assert.equal(describeOption("bsr368"), "Bsr368");
});

test("switching keeps the playback position and carries on playing", () => {
  const music = media();
  const guide = media();
  music.currentTime = 42.5;
  music.paused = false;
  switchStems({ music: music.element, guide: guide.element }, { music: "/m?option=fast", guide: "/g?option=fast" });
  assert.equal(music.src, "/m?option=fast");
  assert.equal(guide.src, "/g?option=fast");
  music.currentTime = 0; // a new source starts at 0 until its length is known
  music.emit("loadedmetadata");
  assert.equal(music.currentTime, 42.5);
  assert.equal(music.paused, false);
  assert.equal(music.plays, 1);
  music.emit("loadedmetadata"); // only the first time
  assert.equal(music.plays, 1);
});

test("switching while paused stays paused, and a song without a guide switches the music only", () => {
  const music = media();
  music.currentTime = 7;
  switchStems({ music: music.element, guide: null }, { music: "/m", guide: "/g" });
  music.currentTime = 0;
  music.emit("loadedmetadata");
  assert.equal(music.currentTime, 7);
  assert.equal(music.plays, 0);
});

test("one kept stem is the stems route of its option", () => {
  assert.equal(keptStemUrl("song/1", "stems6", "drums"), "/data/stems/song%2F1/stems6/drums");
  assert.equal(keptStemUrl("s", "a b", "bass", "http://api"), "http://api/data/stems/s/a%20b/bass");
});

test("the stems an option kept are listed in the mixer's order, whatever the server says", () => {
  const found = { active: "stems6", options: ["high", "stems6"], stems: { stems6: ["piano", "bass", "banjo", "drums"] } };
  assert.deepEqual(keptStemsOf(found, "stems6"), ["drums", "bass", "piano"]);
  assert.deepEqual(keptStemsOf(found, "high"), []);
  assert.deepEqual(keptStemsOf({ active: null, options: [] }, "high"), []); // a server from before kept stems
  assert.deepEqual(keptStemsOf(null, "high"), []);
});
