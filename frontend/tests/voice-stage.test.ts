import { test } from "node:test";
import assert from "node:assert/strict";
import { memoryStorage } from "./helpers.ts";
import { VOICE_BOOST, VOICE_DEFAULT, connectVoice, loadVoiceLevel, saveVoiceLevel } from "../js/voice-stage.js";

/** A node that remembers its settings and what it was connected to. */
class Node {
  kind: string;
  outputs: Node[] = [];
  gain = { value: 1 };
  threshold = { value: 0 };
  ratio = { value: 1 };
  constructor(kind: string) {
    this.kind = kind;
  }
  connect(next: Node): Node {
    this.outputs.push(next);
    return next;
  }
}

function chainFrom(node: Node): Node[] {
  const next = node.outputs[0];
  return next ? [node, ...chainFrom(next)] : [node];
}

const context = (compressor: boolean): AudioContext =>
  ({
    createGain: () => new Node("gain"),
    ...(compressor ? { createDynamicsCompressor: () => new Node("compressor") } : {}),
  }) as unknown as AudioContext;

test("the singer's voice is levelled, boosted and limited before the speakers", () => {
  const source = new Node("source");
  const speakers = new Node("speakers");
  const gain = connectVoice(context(true), source as unknown as AudioNode, speakers as unknown as AudioNode);
  const [, leveller, boost, limiter, out] = chainFrom(source);
  assert.deepEqual([leveller?.kind, boost?.kind, limiter?.kind, out?.kind], ["compressor", "gain", "compressor", "speakers"]);
  assert.equal(boost, gain as unknown as Node);
  assert.ok(leveller && leveller.threshold.value <= -30 && leveller.ratio.value >= 3, "quiet singers come up");
  assert.ok(limiter && limiter.threshold.value >= -10 && limiter.ratio.value >= 12, "and nothing clips");
  assert.ok(VOICE_BOOST > 1, "a full level is louder than the phone sent it");
});

test("a browser with no compressor still lets the voice through", () => {
  const source = new Node("source");
  const speakers = new Node("speakers");
  connectVoice(context(false), source as unknown as AudioNode, speakers as unknown as AudioNode);
  assert.deepEqual(chainFrom(source).map((n) => n.kind), ["source", "gain", "speakers"]);
});

test("the voice level is kept per device, off included, and starts audible", () => {
  const storage = memoryStorage();
  assert.equal(loadVoiceLevel(storage), VOICE_DEFAULT);
  assert.ok(VOICE_DEFAULT >= 0.5);
  saveVoiceLevel(0, storage);
  assert.equal(loadVoiceLevel(storage), 0);
  saveVoiceLevel(5, storage);
  assert.equal(loadVoiceLevel(storage), 1);
  storage.data.set("voiceLevel", "loud");
  assert.equal(loadVoiceLevel(storage), VOICE_DEFAULT);
});
