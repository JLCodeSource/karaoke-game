import { test } from "node:test";
import assert from "node:assert/strict";
import { filterItems, mergeLibrary, queueState, splitLibrary } from "../js/home-library.ts";
import type { SongSummary } from "../js/library.ts";
import type { MusicFile } from "../js/music.ts";

const songs: SongSummary[] = [
  { song_id: "s1", title: "Alpha", artist: "Ann", status: "completed", has_lyrics: true, has_cover: true },
  { song_id: "s2", title: "Beta", status: "processing", has_lyrics: false },
];
const files: MusicFile[] = [
  { file_id: 1, path: "m/a.mp3", title: "Alpha", artist: "Ann", lyrics: "synced", has_pitch: true, song_id: "s1" },
  { file_id: 2, path: "m/b.mp3", title: "Gamma", lyrics: null, has_pitch: false, song_id: null, art_from: "tag" },
  { file_id: 3, path: "m/c.mp3", title: "Delta", lyrics: "plain", song_id: null },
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

test("the filters narrow by lyrics and pitch, and combine", () => {
  const items = mergeLibrary(songs, files);
  const keys = (f: Parameters<typeof filterItems>[1]) => filterItems(items, f).map((i) => i.key);
  assert.deepEqual(keys({ lyrics: false, pitch: false }), ["song:s1", "song:s2", "file:2", "file:3"]);
  assert.deepEqual(keys({ lyrics: true, pitch: false }), ["song:s1", "file:3"]);
  assert.deepEqual(keys({ lyrics: false, pitch: true }), ["song:s1"]);
});

test("an in-game song with notes (a difficulty rating) has pitch; one without notes is not known", () => {
  const rated: SongSummary = { song_id: "r1", title: "Rated", status: "completed", difficulty: { stars: 3 } };
  const unrated: SongSummary = { song_id: "r2", title: "Unrated", status: "completed", difficulty: null };
  const items = mergeLibrary([rated, unrated], []);
  assert.deepEqual(items.map((i) => i.hasPitch), [true, null]);
  assert.deepEqual(filterItems(items, { lyrics: false, pitch: true }).map((i) => i.key), ["song:r1"]);
});

test("a folder file that knows nothing, or says no, does not take pitch away from a song with notes", () => {
  const rated: SongSummary = { song_id: "r1", title: "Rated", status: "completed", difficulty: { stars: 2 } };
  const items = mergeLibrary([rated, { ...rated, song_id: "r3" }], [
    { file_id: 5, path: "m/r1.mp3", title: "Rated", song_id: "r1" },
    { file_id: 6, path: "m/r3.mp3", title: "Rated", song_id: "r3", has_pitch: false },
  ]);
  assert.deepEqual(items.map((i) => i.hasPitch), [true, true]);
});

test("the library splits into ready to sing, the pool of unprocessed files, and the queue of songs not ready yet", () => {
  const more: SongSummary[] = [...songs, { song_id: "s3", title: "Failing", status: "failed" }, { song_id: "s4", title: "Waiting", status: "queued" }];
  const items = mergeLibrary(more, files);
  const split = splitLibrary(items);
  assert.deepEqual(split.ready.map((i) => i.key), ["song:s1"]);
  assert.deepEqual(split.queue.map((i) => i.key), ["song:s2", "song:s3", "song:s4"]);
  assert.deepEqual(split.pool.map((i) => i.key), ["file:2", "file:3"]);
});

test("a queued song says whether it waits, is being prepared, failed, or is ready", () => {
  const state = (status: string | null) => queueState({ ...mergeLibrary([{ song_id: "x", title: "X", status: status ?? undefined }], [])[0]! });
  assert.equal(state("queued"), "queued");
  assert.equal(state("processing"), "processing");
  assert.equal(state("failed"), "failed");
  assert.equal(state("completed"), "ready");
  assert.equal(state(null), "queued", "a song whose status is unknown waits");
});

test("a file whose name is unknown says so, and the filter keeps only those", () => {
  const unknown: MusicFile = { file_id: 5, path: "m/Track 01.mp3", title: "Track 01", name_unknown: true, renamed_from: "Track 01.mp3", song_id: null };
  const known: MusicFile = { file_id: 6, path: "m/e.mp3", title: "Echo", name_unknown: false, song_id: null };
  const items = mergeLibrary([], [unknown, known]);
  assert.deepEqual(items.map((i) => [i.key, i.nameUnknown, i.renamedFrom]), [
    ["file:5", true, "Track 01.mp3"],
    ["file:6", false, null],
  ]);
  assert.deepEqual(filterItems(items, { lyrics: false, pitch: false, unknown: true }).map((i) => i.key), ["file:5"]);
  assert.equal(filterItems(items, { lyrics: false, pitch: false }).length, 2);
});
