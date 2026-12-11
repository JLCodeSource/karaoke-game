// The join code for a named singer (join-code.ts): what the server is asked, and what a refusal says.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchJoinCode } from "../js/join-code.js";
import { reply } from "./helpers.ts";

const room = { room: "r1", playerToken: "pk" };

test("it asks the room for a code for the singer with the player's token, and returns the link and its QR code", async () => {
  const calls: { url: string; method?: string; body: unknown }[] = [];
  const fetchImpl: typeof fetch = async (input, init) => {
    calls.push({ url: String(input), ...(init?.method ? { method: init.method } : {}), body: JSON.parse(String(init?.body)) as unknown });
    return reply({ join_url: "https://x/phone.html#room=r1&token=t&singer=Ann", qr_svg: "<svg/>" });
  };
  const code = await fetchJoinCode(room, "Ann", fetchImpl);
  assert.deepEqual(code, { joinUrl: "https://x/phone.html#room=r1&token=t&singer=Ann", qrSvg: "<svg/>" });
  assert.deepEqual(calls, [{ url: "/api/v1/phone/rooms/r1/join-code", method: "POST", body: { token: "pk", singer: "Ann" } }]);
});

test("a room the server does not know or a refusal is an error naming the status", async () => {
  const refused: typeof fetch = async () => reply({}, { status: 404 });
  await assert.rejects(fetchJoinCode(room, "Ann", refused), /Could not make a code \(404\)/);
});
