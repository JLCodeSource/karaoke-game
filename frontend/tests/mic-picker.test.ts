// Which microphone a phone sings into: the one the singer chose before, else a clip mic or headset that is plugged in,
// else whatever the browser picks.
import { test } from "node:test";
import assert from "node:assert/strict";
import { chooseMic, listMics } from "../js/mic-picker.js";

const device = (deviceId: string, label: string, kind: MediaDeviceKind = "audioinput") => ({ deviceId, label, kind }) as MediaDeviceInfo;
const builtIn = device("a", "Speakerphone");
const earpiece = device("b", "Headset earpiece");
const bluetooth = device("c", "Bluetooth headset");
const wired = device("d", "Wired headset");
const usb = device("e", "USB-Audio - Clip Mic");

test("only real microphones are listed: no speakers, cameras or the browser's 'default' stand-in", () => {
  const devices = [device("default", "Default"), builtIn, device("s", "Speaker", "audiooutput"), device("v", "Camera", "videoinput"), usb];
  assert.deepEqual(listMics(devices), [{ id: "a", label: "Speakerphone" }, { id: "e", label: "USB-Audio - Clip Mic" }]);
});

test("a microphone the browser has not named yet is numbered", () => {
  assert.deepEqual(listMics([device("a", ""), device("b", "")]), [{ id: "a", label: "Microphone 1" }, { id: "b", label: "Microphone 2" }]);
});

test("the one chosen before on this phone wins, while it is plugged in", () => {
  const mics = listMics([builtIn, bluetooth, usb]);
  assert.equal(chooseMic(mics, "c"), "c");
  assert.equal(chooseMic(mics, "gone"), "e");
});

test("with nothing chosen: a USB mic, else a wired one, else Bluetooth (call quality)", () => {
  assert.equal(chooseMic(listMics([builtIn, bluetooth, wired, usb]), null), "e");
  assert.equal(chooseMic(listMics([builtIn, bluetooth, wired]), null), "d");
  assert.equal(chooseMic(listMics([builtIn, bluetooth]), null), "c");
});

test("with only the phone's own microphones, the browser's choice stands", () => {
  assert.equal(chooseMic(listMics([builtIn, earpiece]), null), null);
});
