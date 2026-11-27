import { test } from "node:test";
import assert from "node:assert/strict";
import { describeError, responseDetail } from "../js/errors.js";
import { reply } from "./helpers.ts";

test("the detail of a failed response is its text, or null", async () => {
  assert.equal(await responseDetail(reply({ detail: "No such song" }, { status: 404 })), "No such song");
  assert.equal(await responseDetail(reply({ detail: [{ msg: "odd" }] }, { status: 422 })), null);
  assert.equal(await responseDetail(reply({})), null);
  const notJson = { ok: false, status: 502, json: async () => Promise.reject(new SyntaxError("x")) } as unknown as Response;
  assert.equal(await responseDetail(notJson), null);
});

test("describing what was thrown", () => {
  assert.equal(describeError(new Error("boom")), "boom");
  assert.equal(describeError("offline"), "offline");
});
