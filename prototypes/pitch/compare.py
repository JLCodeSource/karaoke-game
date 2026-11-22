"""
Throwaway benchmark comparing monophonic pitch trackers on isolated vocal stems .

Not part of any service. Trackers live in separate virtualenvs (see docs/pitch-pipelines.md), so
this one file has three sub-commands that only import what they need:

    run     one tracker + one device over the stems and a synthetic signal; writes tracks and timings
    stream  streaming/latency probe (SwiftF0 stream API; RMVPE sliding-window approximation)
    report  numpy only; reads the run output and prints markdown tables

There is NO ground truth for real vocals. The synthetic signal is the only place with true accuracy.
Audio never leaves the machine and nothing here writes audio into the repository.
"""

# ruff: noqa: C901  (throwaway script; long linear report/build functions)
from __future__ import annotations

import argparse
import json
import resource
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

import numpy as np

if TYPE_CHECKING:
    from collections.abc import Callable

GRID = 0.01  # common comparison grid, seconds
SONGS = ("sparse-acoustic", "harmonies-reverb", "rock-backing-vox", "dense-electronic")
SEPARATORS = ("fast", "high")
TRACKERS = ("basicpitch-tf", "basicpitch-onnx", "swiftf0", "rmvpe")
# Voicing thresholds on each tracker's confidence. SwiftF0 0.5 is the package default,
# RMVPE 0.03 threshold (not tuned); basic-pitch is note based (confidence is 1 inside a note).
DEFAULT_THRESHOLD = {"basicpitch-tf": 0.5, "basicpitch-onnx": 0.5, "swiftf0": 0.5, "rmvpe": 0.03}
SYNTH_SR = 44100


# --------------------------------------------------------------------------- synthetic signal


def _midi_to_hz(midi: np.ndarray | float) -> np.ndarray | float:
    return 440.0 * 2.0 ** ((np.asarray(midi) - 69.0) / 12.0)


def make_synth(seed: int = 7) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Return {name: (audio, true_f0_on_GRID)}; true f0 is 0 where unvoiced."""
    rng = np.random.default_rng(seed)
    out: dict[str, tuple[np.ndarray, np.ndarray]] = {}

    # (a) vocal-like note sequence: harmonic stack, vibrato, short glides, gaps.
    notes = [57, 60, 64, 67, 72, 69, 65, 62, 55, 59, 66, 71, 76, 74, 67, 52]
    segments: list[tuple[float, float, float]] = []  # (start_hz, end_hz, seconds); 0 hz = silence
    for i, midi in enumerate(notes):
        hz = float(_midi_to_hz(midi))
        segments.append((hz, hz, 0.6 + 0.1 * (i % 3)))
        segments.append((hz, float(_midi_to_hz(notes[(i + 1) % len(notes)])) if i % 4 == 3 else hz, 0.12))
        segments.append((0.0, 0.0, 0.25))
    n_total = int(sum(s[2] for s in segments) * SYNTH_SR)
    f0_audio = np.zeros(n_total)
    pos = 0
    for start_hz, end_hz, secs in segments:
        n = int(secs * SYNTH_SR)
        if start_hz > 0:
            f0_audio[pos : pos + n] = np.geomspace(start_hz, end_hz, n)
        pos += n
    t = np.arange(n_total) / SYNTH_SR
    vib = 1.0 + 0.0174 * np.sin(2 * np.pi * 5.5 * t)  # about +-30 cents
    f0_audio = np.where(f0_audio > 0, f0_audio * vib, 0.0)
    phase = 2 * np.pi * np.cumsum(f0_audio) / SYNTH_SR
    sig = np.zeros(n_total)
    for h in range(1, 9):
        sig += np.sin(h * phase) / h
    sig *= (f0_audio > 0) * 0.3
    # 10 ms raised-cosine-ish edges so note gates do not click
    k = np.ones(441) / 441
    sig = np.convolve(sig, k, mode="same")
    out["notes-clean"] = (sig, f0_audio)
    noise = rng.standard_normal(n_total)
    gain = np.sqrt(np.mean(sig[f0_audio > 0] ** 2) / np.mean(noise**2) / 10.0)  # 10 dB SNR
    out["notes-snr10"] = (sig + gain * noise, f0_audio)

    # (b) exponential sine sweep 110 -> 880 Hz, 4 s
    n = 4 * SYNTH_SR
    inst = np.geomspace(110.0, 880.0, n)
    sweep = 0.3 * np.sin(2 * np.pi * np.cumsum(inst) / SYNTH_SR)
    out["sweep"] = (sweep, inst)

    result = {}
    for name, (audio, f0) in out.items():
        idx = np.minimum((np.arange(0, len(audio) / SYNTH_SR, GRID) * SYNTH_SR).astype(int), len(audio) - 1)
        result[name] = (audio.astype(np.float32), f0[idx])
    return result


# --------------------------------------------------------------------------- resource sampling


class GpuSampler:
    """Polls nvidia-smi for total used memory; peak minus the pre-load baseline is the tracker's footprint."""

    def __init__(self) -> None:
        self.baseline = self._used()
        self.peak = self.baseline
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    @staticmethod
    def _used() -> int:
        try:
            res = subprocess.run(  # noqa: S603 - fixed arguments, no shell
                [shutil.which("nvidia-smi") or "nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                check=True,
                timeout=5,
            )
            return int(res.stdout.strip().splitlines()[0])
        except (OSError, subprocess.SubprocessError, ValueError):
            return 0

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.peak = max(self.peak, self._used())
            time.sleep(0.05)

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()

    @property
    def peak_mib(self) -> int:
        return self.peak - self.baseline


# --------------------------------------------------------------------------- trackers


def _rasterise_notes(note_events: list[Any], duration: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    t = np.arange(0.0, duration, GRID)
    f0 = np.zeros_like(t)
    conf = np.zeros_like(t)
    for start, end, midi, amp, *_ in note_events:
        sel = (t >= start) & (t < end) & (amp >= conf)
        f0[sel] = _midi_to_hz(midi)
        conf[sel] = max(float(amp), 1e-3)
    return t, f0, conf


def build_tracker(
    name: str, device: str
) -> tuple[Callable[[Path], tuple[np.ndarray, np.ndarray, np.ndarray]], dict[str, Any]]:
    """Load a tracker; returns (file -> (t, f0_hz, conf), info). Imports are local to the tracker's venv."""
    import soundfile as sf

    info: dict[str, Any] = {}
    if name.startswith("basicpitch"):
        from basic_pitch import ICASSP_2022_MODEL_PATH
        from basic_pitch.inference import Model, predict

        model_path = Path(ICASSP_2022_MODEL_PATH)
        if name == "basicpitch-onnx":
            import onnxruntime as ort

            ort.preload_dlls()
            model_path = model_path.parent / "nmp.onnx"
        model = Model(model_path)
        if name == "basicpitch-onnx":
            import onnxruntime as ort

            providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if device == "cuda" else ["CPUExecutionProvider"]
            model.model = ort.InferenceSession(str(model_path), providers=providers)
            info["providers"] = model.model.get_providers()
        info["model_bytes"] = (
            sum(p.stat().st_size for p in model_path.rglob("*") if p.is_file())
            if model_path.is_dir()
            else (model_path.stat().st_size)
        )

        def run_bp(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
            _, _, events = predict(path, model)
            return _rasterise_notes(events, sf.info(path).duration)

        return run_bp, info

    if name == "swiftf0":
        import onnxruntime as ort
        from swift_f0 import SwiftF0
        from swift_f0 import core as sw_core

        det = SwiftF0()
        if device == "cuda":
            ort.preload_dlls()
            det.session = ort.InferenceSession(
                str(Path(sw_core.__file__).with_name("model.onnx")),
                providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
            )
        info["providers"] = det.session.get_providers()
        info["model_bytes"] = Path(sw_core.__file__).with_name("model.onnx").stat().st_size

        def run_sw(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
            res = det.detect_file(path)
            return np.asarray(res.timestamps), np.asarray(res.pitch_hz), np.asarray(res.confidence)

        return run_sw, info

    if name == "rmvpe":
        import onnxruntime as ort
        from rmvpe_onnx import RMVPE

        if device == "cuda":
            ort.preload_dlls()
        rm = RMVPE(device=device)
        info["providers"] = rm.session.get_providers()
        info["model_bytes"] = Path(rm.model_path).stat().st_size

        def run_rm(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
            audio, sr = sf.read(path, dtype="float32", always_2d=True)
            tt, ff, cc, _ = rm.predict(audio.mean(axis=1), sr)
            return tt, ff, cc

        return run_rm, info

    msg = f"unknown tracker {name}"
    raise ValueError(msg)


# --------------------------------------------------------------------------- run


def cmd_run(args: argparse.Namespace) -> None:
    import soundfile as sf

    out = Path(args.out)
    (out / "tracks").mkdir(parents=True, exist_ok=True)
    (out / "synth").mkdir(parents=True, exist_ok=True)

    files: dict[str, Path] = {}
    for sep in SEPARATORS:
        for song in SONGS:
            files[f"{sep}/{song}"] = Path(args.audio_root) / sep / f"{song}.vocals.wav"
    for name, (audio, f0) in make_synth().items():
        wav = out / "synth" / f"{name}.wav"
        sf.write(wav, audio, SYNTH_SR)
        np.save(out / "synth" / f"{name}.f0.npy", f0)
        files[f"synth/{name}"] = wav

    with GpuSampler() as gpu:
        t0 = time.perf_counter()
        fn, info = build_tracker(args.tracker, args.device)
        load_s = time.perf_counter() - t0
        warm = files["synth/sweep"]
        fn(warm)  # untimed warm-up: kernel selection, allocator, lazy init
        rows = []
        for key, path in files.items():
            dur = sf.info(path).duration
            times = []
            for _ in range(args.repeats):
                t0 = time.perf_counter()
                t, f0, conf = fn(path)
                times.append(time.perf_counter() - t0)
            safe = key.replace("/", "__")
            np.savez_compressed(out / "tracks" / f"{args.tracker}.{args.device}.{safe}.npz", t=t, f0=f0, conf=conf)
            rows.append({"item": key, "audio_s": dur, "runtime_s": float(np.median(times)), "runs": times})
    peak_rss_mib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    summary = {
        "tracker": args.tracker,
        "device": args.device,
        "load_s": load_s,
        "peak_rss_mib": peak_rss_mib,
        "gpu_peak_mib": gpu.peak_mib,
        "gpu_baseline_mib": gpu.baseline,
        "info": info,
        "rows": rows,
    }
    (out / f"timing.{args.tracker}.{args.device}.json").write_text(json.dumps(summary, indent=1))
    real = [r for r in rows if not r["item"].startswith("synth")]
    rtf = sum(r["runtime_s"] for r in real) / sum(r["audio_s"] for r in real)
    print(
        f"{args.tracker}/{args.device}: RTF {rtf:.4f}, load {load_s:.2f}s, rss {peak_rss_mib:.0f} MiB, gpu +{gpu.peak_mib} MiB"
    )


# --------------------------------------------------------------------------- stream probe


def cmd_stream(args: argparse.Namespace) -> None:
    import onnxruntime as ort
    import soundfile as sf

    audio, sr = sf.read(Path(args.audio_root) / args.stem / f"{args.song}.vocals.wav", dtype="float32", always_2d=True)
    mono = audio.mean(axis=1)
    chunk = int(sr * args.chunk_ms / 1000)
    res: dict[str, Any] = {"device": args.device, "chunk_ms": args.chunk_ms, "audio_s": len(mono) / sr}

    if args.tracker == "swiftf0":
        from swift_f0 import SwiftF0
        from swift_f0 import core as sw_core

        det = SwiftF0(spin=False)
        if args.device == "cuda":
            ort.preload_dlls()
            det.session = ort.InferenceSession(
                str(Path(sw_core.__file__).with_name("model.onnx")),
                providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
            )
        det.detect(mono[:sr], sr)  # warm-up
        stream = det.stream()
        lat, pitches = [], []
        for i in range(0, len(mono), chunk):
            t0 = time.perf_counter()
            r = stream.push(mono[i : i + chunk], sr)
            lat.append(time.perf_counter() - t0)
            pitches.append(np.asarray(r.pitch_hz))
        pitches.append(np.asarray(stream.flush().pitch_hz))
        streamed = np.concatenate(pitches)
        offline = np.asarray(det.detect(mono, sr).pitch_hz)
        n = min(len(streamed), len(offline))
        res["parity_max_abs_diff_hz"] = float(np.max(np.abs(streamed[:n] - offline[:n])))
        res["lookahead_ms"] = sw_core.LOOKAHEAD_FRAMES * sw_core.FRAME_PERIOD * 1000
    else:
        from rmvpe_onnx import RMVPE

        if args.device == "cuda":
            ort.preload_dlls()
        rm = RMVPE(device=args.device)
        win, hop = int(sr * args.window_s), chunk
        rm.predict(mono[:win], sr)
        lat = []
        for i in range(win, len(mono), hop):
            t0 = time.perf_counter()
            rm.predict(mono[i - win : i], sr)
            lat.append(time.perf_counter() - t0)
        res["window_s"] = args.window_s
        res["note"] = "sliding-window approximation: RMVPE has no streaming API; each call re-runs the whole window"

    lat_ms = np.asarray(lat) * 1000
    res.update(
        calls=len(lat_ms),
        p50_ms=float(np.percentile(lat_ms, 50)),
        p95_ms=float(np.percentile(lat_ms, 95)),
        p99_ms=float(np.percentile(lat_ms, 99)),
        max_ms=float(lat_ms.max()),
        late_calls=int((lat_ms > args.chunk_ms).sum()),
        rtf=float(lat_ms.sum() / 1000 / res["audio_s"]),
    )
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"stream.{args.tracker}.{args.device}.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res))


# --------------------------------------------------------------------------- report


def _on_grid(track: dict[str, np.ndarray], n: int, threshold: float) -> tuple[np.ndarray, np.ndarray]:
    """Nearest-frame resample of a track onto the common grid -> (f0_hz, voiced)."""
    t = track["t"]
    idx = np.clip(np.searchsorted(t, np.arange(n) * GRID), 0, len(t) - 1)
    idx = np.where(
        np.abs(t[np.maximum(idx - 1, 0)] - np.arange(n) * GRID) < np.abs(t[idx] - np.arange(n) * GRID), idx - 1, idx
    )
    f0, conf = track["f0"][idx], track["conf"][idx]
    voiced = (conf >= threshold) & (f0 > 20)
    return np.where(voiced, f0, 0.0), voiced


def _cents(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    cents: np.ndarray = 1200.0 * np.log2(a / b)
    return cents


def agreement(a: tuple[np.ndarray, np.ndarray], b: tuple[np.ndarray, np.ndarray], tol: float = 50.0) -> dict[str, float]:
    n = min(len(a[0]), len(b[0]))
    fa, va, fb, vb = a[0][:n], a[1][:n], b[0][:n], b[1][:n]
    both, either = va & vb, va | vb
    if not either.any():
        return {"iou": float("nan"), "pitch": float("nan"), "union": float("nan"), "octave": float("nan")}
    c = np.abs(_cents(fa[both], fb[both])) if both.any() else np.zeros(0)
    near_oct = (np.abs(c - 1200) < tol) | (np.abs(c - 2400) < tol)
    return {
        "iou": float(both.sum() / either.sum()),
        "pitch": float((c < tol).mean()) if both.any() else float("nan"),
        "union": float((c < tol).sum() / either.sum()),
        "octave": float(near_oct.mean()) if both.any() else float("nan"),
    }


def _load(out: Path, tracker: str, device: str, key: str) -> dict[str, np.ndarray] | None:
    path = out / "tracks" / f"{tracker}.{device}.{key.replace('/', '__')}.npz"
    if not path.exists():
        return None
    with np.load(path) as z:
        return {k: z[k] for k in z.files}


def cmd_report(args: argparse.Namespace) -> None:
    out = Path(args.out)
    timings = {p.name.split(".")[1] + "/" + p.name.split(".")[2]: json.loads(p.read_text()) for p in out.glob("timing.*.json")}
    lines: list[str] = []

    lines += ["## Runtime (30 s clips, 8 stems = 240 s audio; median of repeats, file in -> frames out)", ""]
    lines += [
        "| tracker | device | model | load s | total s | RTF | peak RSS MiB | GPU MiB over baseline |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for _, t in sorted(timings.items()):
        real = [r for r in t["rows"] if not r["item"].startswith("synth")]
        tot, aud = sum(r["runtime_s"] for r in real), sum(r["audio_s"] for r in real)
        lines.append(
            f"| {t['tracker']} | {t['device']} | {t['info'].get('model_bytes', 0) / 1024:.0f} KiB "
            f"| {t['load_s']:.2f} | {tot:.2f} "
            f"| {tot / aud:.4f} | {t['peak_rss_mib']:.0f} | {t['gpu_peak_mib'] if t['device'] == 'cuda' else '-'} |",
        )
    lines.append("")

    # Voiced fraction, primary device per tracker (cpu tracks; GPU tracks only differ by float noise)
    lines += ["## Voiced frame fraction (10 ms grid, default thresholds)", ""]
    lines += ["| tracker | " + " | ".join(f"{s}/{g}" for g in SEPARATORS for s in SONGS) + " |", "|---|" + "---|" * 8]
    grids: dict[tuple[str, str], tuple[np.ndarray, np.ndarray]] = {}
    for tr in TRACKERS:
        cells = []
        for sep in SEPARATORS:
            for song in SONGS:
                key = f"{sep}/{song}"
                trk = _load(out, tr, "cpu", key)
                if trk is None:
                    cells.append("n/a")
                    continue
                f0, v = _on_grid(trk, int(30 / GRID), DEFAULT_THRESHOLD[tr])
                grids[tr, key] = (f0, v)
                cells.append(f"{v.mean():.2f}")
        lines.append(f"| {tr} | " + " | ".join(cells) + " |")
    lines.append("")

    present = [tr for tr in TRACKERS if any(k[0] == tr for k in grids)]
    for tol in (50.0, 100.0):
        lines += [f"## Pairwise tracker agreement, same stem, within {tol:.0f} cents (mean over 8 stems)", ""]
        lines += [
            "| A | B | voicing IoU | pitch agree (both voiced) | agree / union | octave-off share |",
            "|---|---|---|---|---|---|",
        ]
        for i, a in enumerate(present):
            for b in present[i + 1 :]:
                rows = [
                    agreement(grids[a, f"{sep}/{song}"], grids[b, f"{sep}/{song}"], tol)
                    for sep in SEPARATORS
                    for song in SONGS
                    if (a, f"{sep}/{song}") in grids and (b, f"{sep}/{song}") in grids
                ]
                m = {k: np.nanmean([r[k] for r in rows]) for k in rows[0]}
                lines.append(f"| {a} | {b} | {m['iou']:.2f} | {m['pitch']:.2f} | {m['union']:.2f} | {m['octave']:.3f} |")
        lines.append("")

    lines += ["## Stability across separators: fast vs high stem of the same song, same tracker (within 50 cents)", ""]
    lines += ["| tracker | " + " | ".join(SONGS) + " |", "|---|" + "---|" * len(SONGS)]
    for tr in present:
        cells = []
        for song in SONGS:
            fast, high = grids.get((tr, f"fast/{song}")), grids.get((tr, f"high/{song}"))
            if fast is None or high is None:
                cells.append("n/a")
                continue
            r = agreement(fast, high)
            cells.append(f"IoU {r['iou']:.2f} / pitch {r['pitch']:.2f}")
        lines.append(f"| {tr} | " + " | ".join(cells) + " |")
    lines.append("")

    lines += ["## Synthetic ground truth (known f0; tolerance 50 cents)", ""]
    lines += [
        "| tracker | signal | RPA (voiced truth) | voicing recall | false alarm (unvoiced truth) | median abs err cents |",
        "|---|---|---|---|---|---|",
    ]
    for tr in present:
        for name in ("notes-clean", "notes-snr10", "sweep"):
            trk = _load(out, tr, "cpu", f"synth/{name}")
            truth_path = out / "synth" / f"{name}.f0.npy"
            if trk is None or not truth_path.exists():
                continue
            truth = np.load(truth_path)
            f0, v = _on_grid(trk, len(truth), DEFAULT_THRESHOLD[tr])
            tv = truth > 0
            err = np.abs(_cents(f0[tv & v], truth[tv & v])) if (tv & v).any() else np.zeros(0)
            fa = f"{v[~tv].mean():.3f}" if (~tv).any() else "-"
            med = f"{np.median(err):.1f}" if len(err) else "-"
            lines.append(
                f"| {tr} | {name} | {(err < 50).sum() / tv.sum():.3f} | {(tv & v).sum() / tv.sum():.3f} | {fa} | {med} |"
            )
    lines.append("")

    streams = sorted(out.glob("stream.*.json"))
    if streams:
        lines += [
            "## Streaming probe",
            "",
            "| tracker | device | chunk ms | calls | p50 ms | p95 ms | p99 ms | max ms | late calls | RTF | notes |",
        ]
        lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
        for p in streams:
            s = json.loads(p.read_text())
            tr = p.name.split(".")[1]
            note = (
                f"lookahead {s['lookahead_ms']:.0f} ms, parity {s['parity_max_abs_diff_hz']:.3g} Hz"
                if "lookahead_ms" in s
                else s["note"]
            )
            lines.append(
                f"| {tr} | {s['device']} | {s['chunk_ms']} | {s['calls']} | {s['p50_ms']:.2f} | {s['p95_ms']:.2f} "
                f"| {s['p99_ms']:.2f} "
                f"| {s['max_ms']:.2f} | {s['late_calls']} | {s['rtf']:.3f} | {note} |",
            )
        lines.append("")
    text = "\n".join(lines)
    print(text)
    if args.markdown:
        Path(args.markdown).write_text(text + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--out", default="results", help="output directory (keep outside the repo)")
    common.add_argument("--audio-root", default="/audio", help="dir holding fast/ and high/ <song>.vocals.wav")

    r = sub.add_parser("run", parents=[common])
    r.add_argument("--tracker", choices=TRACKERS, required=True)
    r.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    r.add_argument("--repeats", type=int, default=3)
    r.set_defaults(func=cmd_run)

    s = sub.add_parser("stream", parents=[common])
    s.add_argument("--tracker", choices=("swiftf0", "rmvpe"), required=True)
    s.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    s.add_argument("--stem", choices=SEPARATORS, default="high")
    s.add_argument("--song", choices=SONGS, default="sparse-acoustic")
    s.add_argument("--chunk-ms", type=float, default=20.0)
    s.add_argument("--window-s", type=float, default=1.0, help="rmvpe sliding window")
    s.set_defaults(func=cmd_stream)

    rep = sub.add_parser("report", parents=[common])
    rep.add_argument("--markdown", help="also write the tables to this file")
    rep.set_defaults(func=cmd_report)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
