import { test } from "node:test";
import assert from "node:assert/strict";
import { createJoinCodes, type JoinScreen } from "../js/tv.js";

/** A screen that writes down what it was told: the codes now showing, and the lines announced. */
function recorder(): { screen: JoinScreen; state: { remote: boolean; mic: boolean }; said: string[]; fresh: boolean[] } {
  const state = { remote: true, mic: false }; // the remote's code is on the page from the start
  const said: string[] = [];
  const fresh: boolean[] = [];
  const screen: JoinScreen = {
    remoteCode: (show) => void (state.remote = show),
    micCode(show, isFresh) {
      state.mic = show;
      if (show) fresh.push(isFresh);
    },
    announce: (text) => void said.push(text),
  };
  return { screen, state, said, fresh };
}

test("with no remote connected the TV shows the small connect-a-remote code and nothing else", () => {
  const { screen, state, said } = recorder();
  createJoinCodes(screen).desk({ remotes: 0, mic: 0 });
  assert.deepEqual(state, { remote: true, mic: false });
  assert.match(said.at(-1) ?? "", /scan .*connect a remote/i);
});

test("the connect-a-remote code stays when a remote connects, for the guest who arrives later, and says so", () => {
  const { screen, state, said } = recorder();
  const codes = createJoinCodes(screen);
  codes.desk({ remotes: 0, mic: 0 });
  codes.desk({ remotes: 1, mic: 0 });
  assert.deepEqual(state, { remote: true, mic: false });
  assert.match(said.at(-1) ?? "", /remote connected/i);
});

test("asking for a mic shows a fresh mic code, and announces it", () => {
  const { screen, state, said, fresh } = recorder();
  const codes = createJoinCodes(screen);
  codes.desk({ remotes: 1, mic: 0 });
  codes.desk({ remotes: 1, mic: 1 });
  assert.equal(state.mic, true);
  assert.deepEqual(fresh, [true]);
  assert.match(said.at(-1) ?? "", /scan .*mic/i);
});

test("a mic request that was made before the TV opened does not show a code", () => {
  const { screen, state } = recorder();
  createJoinCodes(screen).desk({ remotes: 1, mic: 5 });
  assert.equal(state.mic, false);
});

test("the mic code goes as soon as a phone joins as a mic, and says so", () => {
  const { screen, state, said } = recorder();
  const codes = createJoinCodes(screen);
  codes.desk({ remotes: 1, mic: 0 });
  codes.desk({ remotes: 1, mic: 1 });
  codes.micJoined(true);
  assert.equal(state.mic, false);
  assert.match(said.at(-1) ?? "", /mic connected/i);
});

test("a phone joining without being asked shows and announces nothing", () => {
  const { screen, said } = recorder();
  const codes = createJoinCodes(screen);
  codes.desk({ remotes: 1, mic: 0 });
  const before = said.length;
  codes.micJoined(true);
  assert.equal(said.length, before);
});

test("asking again after a phone joined shows another fresh code", () => {
  const { screen, state, fresh } = recorder();
  const codes = createJoinCodes(screen);
  codes.desk({ remotes: 1, mic: 0 });
  codes.desk({ remotes: 1, mic: 1 });
  codes.micJoined(true);
  codes.desk({ remotes: 1, mic: 2 });
  assert.equal(state.mic, true);
  assert.deepEqual(fresh, [true, true]);
});

test("when the last remote disconnects the connect-a-remote code comes back", () => {
  const { screen, state, said } = recorder();
  const codes = createJoinCodes(screen);
  codes.desk({ remotes: 1, mic: 0 });
  codes.desk({ remotes: 0, mic: 0 });
  assert.equal(state.remote, true);
  assert.match(said.at(-1) ?? "", /remote disconnected/i);
});

test("a desk update that changes nothing announces nothing", () => {
  const { screen, said } = recorder();
  const codes = createJoinCodes(screen);
  codes.desk({ remotes: 0, mic: 0 });
  const before = said.length;
  codes.desk({ remotes: 0, mic: 0 });
  assert.equal(said.length, before);
});
