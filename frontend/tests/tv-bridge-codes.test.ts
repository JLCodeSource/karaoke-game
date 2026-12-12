// The TV page asks its player in the frame to show a mic code (or hide it), and hears when a phone has joined.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installRoomKeeper, tvRoomKeeper, type MicCode } from "../js/tv-bridge.js";

/** The TV page's window with its keeper, and the player's way to it. */
function pair() {
  const tvWindow = {};
  const night = installRoomKeeper(tvWindow);
  const keeper = tvRoomKeeper("?tv=1", tvWindow);
  assert.ok(keeper);
  return { night, keeper };
}

test("a mic code is hidden until the TV page asks for one", () => {
  const { keeper } = pair();
  assert.deepEqual(keeper.code(), { show: false, fresh: false });
});

test("a code the TV page shows is there for a player that starts later, and 'fresh' is for one player only", () => {
  const { night, keeper } = pair();
  night.code(true, true);
  assert.deepEqual(keeper.code(), { show: true, fresh: true });
  assert.deepEqual(keeper.code(), { show: true, fresh: false });
});

test("a player already in the frame is told at once, and that counts as it hearing 'fresh'", () => {
  const { night, keeper } = pair();
  const heard: MicCode[] = [];
  keeper.onCode((code) => heard.push(code));
  night.code(true, true);
  night.code(false, false);
  assert.deepEqual(heard, [{ show: true, fresh: true }, { show: false, fresh: false }]);
  assert.deepEqual(keeper.code(), { show: false, fresh: false });
});

test("the player tells the TV page when a phone joined or left as the mic", () => {
  const { night, keeper } = pair();
  const joined: boolean[] = [];
  night.onJoined((on) => joined.push(on));
  keeper.joined(true);
  keeper.joined(false);
  assert.deepEqual(joined, [true, false]);
});

test("a TV page without a code keeper (an older page) shows no code and hears nothing", () => {
  const keeper = tvRoomKeeper("?tv=1", { karaokeTvPhoneRoom: { get: () => null, set: () => {}, handover: () => false } });
  assert.ok(keeper);
  assert.deepEqual(keeper.code(), { show: false, fresh: false });
  assert.doesNotThrow(() => keeper.onCode(() => {}));
  assert.doesNotThrow(() => keeper.joined(true));
});

test("the player tells the TV page when the phone's media stops and when it is back; an older TV page hears nothing", () => {
  const { night, keeper } = pair();
  const heard: string[] = [];
  night.onHealth((health) => heard.push(health));
  keeper.health("reconnecting");
  keeper.health("back");
  assert.deepEqual(heard, ["reconnecting", "back"]);
  const older = tvRoomKeeper("?tv=1", { karaokeTvPhoneRoom: { get: () => null, set: () => {}, handover: () => false } });
  assert.doesNotThrow(() => older?.health("back"));
});

test("asked ahead of a turn, the keeper says whether its singers are new, and tells no player to release again", () => {
  const target: Record<string, unknown> = {};
  const rooms = installRoomKeeper(target);
  const keeper = target["karaokeTvPhoneRoom"] as { handover(): boolean };
  assert.equal(rooms.next(["Ann"]), false, "the night's first singer has nobody to free the room of");
  assert.equal(rooms.next(["Ann"]), false);
  assert.equal(rooms.next(["Cat"]), true);
  rooms.turn(["Cat"]);
  assert.equal(keeper.handover(), false);
});
