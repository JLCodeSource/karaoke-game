import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchStub, reply } from "./helpers.ts";
import { chooseName, HostRequiredError, nameCandidates, undoRename } from "../js/music.ts";

const found = {
  candidates: [{ title: "Blue Harbour", artist: "The Paper Lanterns", source: "playlist", score: 0.85, length: 215 }],
  online: true,
  lookup_failed: false,
  can_rename: true,
};

test("the candidates of a file are read from its names route", async () => {
  const calls: [string, string | undefined][] = [];
  const ok = fetchStub((url, init) => (calls.push([url, init?.method]), reply(found)));
  assert.deepEqual(await nameCandidates(7, { fetchImpl: ok }), found);
  assert.deepEqual(calls, [["/api/v1/music/files/7/names", undefined]]);
});

test("a refused read says why", async () => {
  const refused = fetchStub(() => reply({ detail: "No such indexed file" }, { status: 404 }));
  await assert.rejects(nameCandidates(7, { fetchImpl: refused }), /No such indexed file/);
});

test("choosing a name posts it, with the rename only when asked for", async () => {
  const calls: [string, string | undefined, unknown][] = [];
  const ok = fetchStub((url, init) => (calls.push([url, init?.method, JSON.parse(String(init?.body))]), reply({ path: "x.mp3", title: "Blue Harbour" })));
  await chooseName(7, { title: "Blue Harbour", artist: "The Paper Lanterns" }, { host: true, fetchImpl: ok });
  await chooseName(7, { title: "Blue Harbour", artist: "The Paper Lanterns", rename: true }, { host: true, fetchImpl: ok });
  assert.deepEqual(calls, [
    ["/api/v1/music/files/7/name", "POST", { title: "Blue Harbour", artist: "The Paper Lanterns", rename: false }],
    ["/api/v1/music/files/7/name", "POST", { title: "Blue Harbour", artist: "The Paper Lanterns", rename: true }],
  ]);
});

test("a refused rename passes the server's reason on, and a missing host session is its own error", async () => {
  const taken = fetchStub(() => reply({ detail: "A file with that name is already in the folder" }, { status: 409 }));
  await assert.rejects(chooseName(7, { title: "a", artist: "b", rename: true }, { host: true, fetchImpl: taken }), /already in the folder/);
  const signedOut = fetchStub(() => reply({ detail: "Host only" }, { status: 401 }));
  await assert.rejects(chooseName(7, { title: "a", artist: "b" }, { host: true, fetchImpl: signedOut }), HostRequiredError);
});

test("undo posts to the undo route", async () => {
  const calls: [string, string | undefined][] = [];
  const ok = fetchStub((url, init) => (calls.push([url, init?.method]), reply({ path: "Track 01.mp3", title: "Blue Harbour" })));
  assert.equal((await undoRename(7, { host: true, fetchImpl: ok })).path, "Track 01.mp3");
  assert.deepEqual(calls, [["/api/v1/music/files/7/name/undo", "POST"]]);
});
