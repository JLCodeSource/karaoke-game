"""SwiftF0 live-use experiment: accuracy and cost against how many future frames the model may see.

A streamed SwiftF0 frame is only "final" once 10 later frames exist (160 ms). This measures what is lost with less
lookahead, on the synthetic melody from melody.mjs. Run it with ./swiftf0.sh (containers; nothing is installed).
"""

import sys
import time

import numpy as np
import numpy.typing as npt
import onnxruntime as ort
import soxr

HOP = 256
RATE = 16000
LEFT = 11  # frames of history the model needs for a settled result
STRIDE = 4  # frames per run: one run yields STRIDE frames, so cost per second falls by the same factor

Samples = npt.NDArray[np.float32]


def load(data_dir: str) -> tuple[Samples, Samples]:
    signal48 = np.fromfile(f"{data_dir}/melody48.f32", dtype=np.float32)
    f0_48 = np.fromfile(f"{data_dir}/f0_48.f32", dtype=np.float32)
    return soxr.resample(signal48, 48000, RATE).astype(np.float32), f0_48


def make_session(model: str) -> ort.InferenceSession:
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return ort.InferenceSession(model, options, providers=["CPUExecutionProvider"])


def run(session: ort.InferenceSession, audio: Samples) -> tuple[Samples, Samples]:
    pitch, confidence = session.run(
        ["pitch", "confidence"],
        {
            "audio": audio[None, :],
            "fmin": np.asarray(70, dtype=np.float32),
            "fmax": np.asarray(900, dtype=np.float32),
        },
    )
    return pitch[0], confidence[0]


class Tally:
    """Counts voiced frames as right (within 50 cents), octave error, wrong or missed."""

    def __init__(self, f0_48: Samples) -> None:
        self.f0_48 = f0_48
        self.voiced = self.right = self.octave = self.wrong = self.missed = 0
        self.errors: list[float] = []

    def truth(self, frame: int) -> float:
        centre = int((frame * HOP + HOP // 2) / RATE * 48000)
        return float(self.f0_48[min(centre, len(self.f0_48) - 1)])

    def add(self, frame: int, hz: float, confidence: float) -> None:
        truth = self.truth(frame)
        if truth == 0:
            return
        self.voiced += 1
        if confidence < 0.5:
            self.missed += 1
            return
        cents = float(1200 * np.log2(hz / truth))
        folded = cents - 1200 * round(cents / 1200)
        if abs(cents) <= 50:
            self.right += 1
            self.errors.append(abs(cents))
        elif abs(folded) <= 50:
            self.octave += 1
        else:
            self.wrong += 1

    def summary(self) -> str:
        def pct(count: int) -> str:
            return f"{100 * count / self.voiced:.1f}%"

        median = float(np.median(self.errors)) if self.errors else float("nan")
        return (
            f"right {pct(self.right)} octave {pct(self.octave)} wrong {pct(self.wrong)} "
            f"miss {pct(self.missed)} median {median:.1f} cents"
        )


def main(model: str, data_dir: str) -> None:
    signal, f0_48 = load(data_dir)
    session = make_session(model)
    frames = len(signal) // HOP

    # reference: the whole signal at once, full context in both directions
    start = time.perf_counter()
    pitch, confidence = run(session, signal)
    batch_ms = (time.perf_counter() - start) * 1000
    tally = Tally(f0_48)
    for i in range(frames):
        tally.add(i, float(pitch[i]), float(confidence[i]))
    print(f"batch, full context: {tally.summary()} ({batch_ms:.0f} ms for {len(signal) / RATE:.0f} s of audio)")

    for lookahead in (0, 1, 2, 4, 6, 10):
        tally = Tally(f0_48)
        times: list[float] = []
        for i in range(0, frames - 12, STRIDE):
            lo = max(0, i - LEFT)
            audio = signal[lo * HOP : (i + lookahead + 1) * HOP]
            start = time.perf_counter()
            p, c = run(session, audio)
            times.append((time.perf_counter() - start) * 1000)
            tally.add(i, float(p[i - lo]), float(c[i - lo]))
        window = (LEFT + lookahead + 1) * HOP
        print(
            f"lookahead {lookahead:2d} frames ({lookahead * 16:3d} ms): {tally.summary()} | "
            f"window {window} samples, {np.median(times):.2f} ms per run"
        )


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
