import { test } from "node:test";
import assert from "node:assert/strict";
import { describeOption, fetchStemOptions, stemUrls } from "../js/stem-options.js";
import { fetchStub, reply } from "./helpers.ts";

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
