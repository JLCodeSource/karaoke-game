import { test } from "node:test";
import assert from "node:assert/strict";
import { filterItems, mergeLibrary } from "../js/home-library.ts";
import type { SongSummary } from "../js/library.ts";
import type { MusicFile } from "../js/music.ts";

const songs: SongSummary[] = [
  { song_id: "s1", title: "Alpha", artist: "Ann", status: "completed", has_lyrics: true, has_cover: true },
  { song_id: "s2", title: "Beta", status: "processing", has_lyrics: false },
];
const files: MusicFile[] = [
  { file_id: 1, path: "a.mp3", root_path: "m/a.mp3", title: "Alpha", artist: "Ann", lyrics: "synced", pitch_found: true, song_id: "s1" },
  { file_id: 2, path: "b.mp3", root_path: "m/b.mp3", title: "Gamma", lyrics: null, pitch_found: false, song_id: null, art_from: "tag" },
  { file_id: 3, path: "c.mp3", root_path: "m/c.mp3", title: "Delta", lyrics: "plain", song_id: null },
];

test("catalog songs come first and an imported file joins its song instead of repeating it", () => {
  const items = mergeLibrary(songs, files);
  assert.deepEqual(
    items.map((i) => [i.key, i.title, i.inGame, i.inFolder]),
    [
      ["song:s1", "Alpha", true, true],
      ["song:s2", "Beta", true, false],
      ["file:2", "Gamma", false, true],
      ["file:3", "Delta", false, true],
    ],
  );
  const [alpha, beta, gamma, delta] = items;
  assert.equal(alpha?.fileId, 1);
  assert.equal(alpha?.songId, "s1");
  assert.equal(alpha?.hasPitch, true);
  assert.equal(alpha?.cover, "/api/v1/songs/s1/cover");
  assert.equal(beta?.status, "processing");
  assert.equal(beta?.hasLyrics, false);
  assert.equal(beta?.hasPitch, null);
  assert.equal(gamma?.hasLyrics, false);
  assert.equal(gamma?.hasPitch, false);
  assert.equal(gamma?.status, null);
  assert.equal(gamma?.cover, "/api/v1/music/art?path=m%2Fb.mp3");
  assert.equal(delta?.hasLyrics, true);
  assert.equal(delta?.hasPitch, null);
});

test("a file already in the game whose song the search did not list still shows once, as in the game", () => {
  const items = mergeLibrary([], [{ file_id: 9, path: "z.mp3", title: "Zed", song_id: "s9" }]);
  assert.deepEqual(items.map((i) => [i.key, i.inGame, i.inFolder, i.songId]), [["song:s9", true, true, "s9"]]);
});

test("the filters narrow by where a song is, lyrics and pitch, and combine", () => {
  const items = mergeLibrary(songs, files);
  const keys = (f: Parameters<typeof filterItems>[1]) => filterItems(items, f).map((i) => i.key);
  assert.deepEqual(keys({ where: "all", lyrics: false, pitch: false }), ["song:s1", "song:s2", "file:2", "file:3"]);
  assert.deepEqual(keys({ where: "game", lyrics: false, pitch: false }), ["song:s1", "song:s2"]);
  assert.deepEqual(keys({ where: "folders", lyrics: false, pitch: false }), ["song:s1", "file:2", "file:3"]);
  assert.deepEqual(keys({ where: "all", lyrics: true, pitch: false }), ["song:s1", "file:3"]);
  assert.deepEqual(keys({ where: "all", lyrics: false, pitch: true }), ["song:s1"]);
  assert.deepEqual(keys({ where: "folders", lyrics: true, pitch: true }), ["song:s1"]);
});
