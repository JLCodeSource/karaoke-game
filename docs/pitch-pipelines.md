# Pitch pipelines for vocal-stem note mapping

Research and throwaway prototype (the result is now implemented in `notes_service`, the directory that began as `basicpitch_service`). Script: `prototypes/pitch/compare.py`.
The test audio is not included in this repository; only numbers are recorded here.

## Recommendation

| Use | Pick | Why |
|---|---|---|
| (a) Offline note mapping | **SwiftF0** as the frame-level f0 tracker; keep **RMVPE** as the accuracy reference / fallback for hard stems | SwiftF0 is 132 KiB, ONNX-only (no torch/TF), RTF 0.007 on CPU, about 4 to 5x faster than RMVPE, and near-exact on synthetic notes. RMVPE is the most accurate on glides and low pitches, but is a 345 MiB model with 1.4 GB RSS. |
| (b) Real-time path | **SwiftF0 streaming API on CPU** | p95 3.1 ms per 20 ms chunk, no late chunks, 160 ms algorithmic lookahead, stream output identical to offline (max diff 2e-5 Hz). It does not need the GPU, so it does not compete with the separator. |
| Baseline | basic-pitch: replace TF with its bundled ONNX model if kept | Same notes as the TF build (100% identical output here), runs without TensorFlow, and gets a GPU through onnxruntime. It is note based, so it only gives semitone-quantised notes. |

SwiftF0 and RMVPE both output continuous f0, so notes must be segmented by us (median smoothing, minimum duration, pitch-change splitting). That segmentation is the main work left; basic-pitch gives notes for free.

## Candidates

| | basic-pitch 0.4.0 | SwiftF0 0.3.0 | RMVPE (`rmvpe-onnx` 0.2.3) |
|---|---|---|---|
| Source | Spotify, PyPI `basic-pitch` | lars76/swift-f0, PyPI `swift-f0`, arXiv 2508.18440 | RMVPE; PyPI `rmvpe-onnx` |
| Licence | Apache-2.0 | MIT | MIT (package and weights, as stated by the package; the original RMVPE repo is reported Apache-2.0, not re-checked) |
| Model | 137 KiB ONNX (also 465 KiB TF saved model) | 132 KiB ONNX, about 96k parameters | 345 MiB ONNX, downloaded on first use (SHA-256 checked) |
| Runtime deps | TensorFlow (production, 2.15) or just onnxruntime | numpy + onnxruntime (+ soxr/soundfile for files) | onnxruntime, librosa, scipy, huggingface-hub |
| Output | note events (start, end, MIDI, amplitude); no continuous f0 | f0 + confidence, 16 ms hop, 46.9 to 2093.75 Hz | f0 + confidence + 360-bin salience, 10 ms hop |
| Streaming | no (whole file) | yes: `SwiftF0.stream()` push/flush, 160 ms lookahead | no API; BiGRU over whole window, so only sliding-window re-runs |
| GPU | TF 2.15 pip wheels cannot use this GPU; ONNX build can | package hard-codes the CPU provider; a CUDA session can be swapped in | `device="cuda"` supported |

## Method

- Hardware: RTX A1000 4 GB laptop GPU, 20-thread CPU, nvidia-smi showed 24 MiB in use at every start.
- Isolated venvs under `~/pitch-bench` (outside the repo, no lockfile touched), run in `python:3.11-slim` containers with `--gpus all`; onnxruntime-gpu 1.31.1 with CUDA 13 / cuDNN 9 wheels (`onnxruntime.preload_dlls()`). basic-pitch TF used TF 2.14 (numpy<2), one minor below the 2.15 in the service.
- Input: 4 songs x 2 separators (`fast`, `high`), 30 s each, 44.1 kHz stereo vocal stems = 240 s of audio. Timing is file in, frames out (decode, resample, inference, post-processing), median of 3 repeats after one untimed warm-up; model load is reported separately. GPU memory = peak `nvidia-smi` used minus the pre-load baseline (includes the CUDA context); RSS is whole-process peak including the warm-up.
- All tracks are resampled to a 10 ms grid. Voicing: SwiftF0 confidence >= 0.5 (package default), RMVPE >= 0.03 (not tuned), basic-pitch = inside a note. basic-pitch notes are rasterised without pitch bends, so its f0 is quantised to semitones (bounds its agreement at 50 cents; 100 cent tables are shown too).
- **There is no ground truth for the real vocals.** Agreement between trackers is not accuracy: two trackers can agree and both be wrong (for example on backing-vocal bleed). The only true accuracy figures come from the synthetic signals (harmonic note sequence with vibrato and glides, same plus white noise at 10 dB SNR, and a 4 s exponential pure-tone sweep 110 to 880 Hz).

## Results

### Speed and memory (240 s audio)

| tracker | device | total s | RTF | load s | peak RSS MiB | GPU MiB |
|---|---|---|---|---|---|---|
| basic-pitch TF | cpu | 2.80 | 0.0116 | 3.02 | 617 | - |
| basic-pitch ONNX | cpu | 3.74 | 0.0156 | 3.39 | 546 | - |
| basic-pitch ONNX | A1000 | 2.72 | 0.0113 | 1.68 | 1067 | 114 |
| SwiftF0 | cpu | 1.62 | 0.0068 | 0.31 | 294 | - |
| SwiftF0 | A1000 | 1.46 | 0.0061 | 0.93 | 1006 | 354 |
| RMVPE | cpu | 8.36 | 0.0348 | 2.97 | 1431 | - |
| RMVPE | A1000 | 5.59 | 0.0233 | 2.38 | 1442 | 1128 |

Every candidate is far faster than real time offline. These models are so small that the GPU buys little (SwiftF0 0.0068 to 0.0061) and costs a 350 MiB to 1.1 GiB CUDA footprint on a 4 GB card shared with the separator; CPU is the sensible default. The GPU only helps RMVPE noticeably (1.5x).

### Sanity check on synthetic signals (known f0, 50 cent tolerance)

| tracker | signal | pitch accuracy on voiced truth | voicing recall | false alarm on silence | median error (cents) |
|---|---|---|---|---|---|
| basic-pitch | notes clean | 0.926 | 0.932 | 0.125 | 21.4 |
| basic-pitch | notes SNR 10 dB | 0.806 | 0.808 | 0.058 | 21.4 |
| basic-pitch | sweep | 0.028 | 0.040 | - | 36.0 |
| SwiftF0 | notes clean | 0.984 | 0.986 | 0.045 | 5.1 |
| SwiftF0 | notes SNR 10 dB | 0.993 | 0.998 | 0.087 | 6.0 |
| SwiftF0 | sweep | 0.527 | 0.527 | - | 4.4 |
| RMVPE | notes clean | 1.000 | 1.000 | 0.193 | 1.2 |
| RMVPE | notes SNR 10 dB | 0.999 | 1.000 | 0.215 | 1.4 |
| RMVPE | sweep | 0.985 | 1.000 | - | 2.4 |

Caveats: the signals are synthetic (a sawtooth-like harmonic stack, not a voice), so they show a floor, not real-world accuracy. basic-pitch is note based and is not built for continuous glides, so its sweep row says little. SwiftF0's sweep failures are all below about 330 Hz (accuracy 0.03 at 110 to 150 Hz, 0.0 at 150 to 220 Hz, 0.42 at 220 to 330 Hz, then 0.94 or better above), i.e. a low pure tone with no harmonics; on harmonic notes down to 165 Hz it was fine, but low male voices with weak harmonics are worth testing. RMVPE's 0.2 false-alarm rate on silence is a threshold effect at 0.03 (not tuned).

### Real vocal stems (no ground truth)

Voiced frame fraction per stem (`fast` / `high` separator):

| tracker | sparse-acoustic | harmonies-reverb | rock-backing-vox | dense-electronic |
|---|---|---|---|---|
| basic-pitch | 0.43 / 0.29 | 0.51 / 0.61 | 0.28 / 0.24 | 0.40 / 0.31 |
| SwiftF0 | 0.56 / 0.31 | 0.92 / 0.94 | 0.44 / 0.73 | 0.52 / 0.37 |
| RMVPE | 0.75 / 0.39 | 0.98 / 0.98 | 0.63 / 0.73 | 0.64 / 0.40 |

SwiftF0 and RMVPE call the harmonies-reverb stem voiced for more than 90% of frames, which looks like they are tracking reverb tails and stacked harmonies, not only the lead voice; basic-pitch's minimum note length makes it much more conservative. Which is right needs listening or annotation.

Pairwise agreement, same stem, within 50 cents, mean over the 8 stems:

| A | B | voicing IoU | pitch agree where both voiced | octave-off share |
|---|---|---|---|---|
| basic-pitch | SwiftF0 | 0.54 | 0.72 | 0.07 |
| basic-pitch | RMVPE | 0.53 | 0.63 | 0.07 |
| SwiftF0 | RMVPE | 0.77 | 0.75 | 0.09 |

(At 100 cents: 0.77, 0.69, 0.78.) basic-pitch TF and ONNX outputs are identical on every frame. The roughly 9% octave-off share between SwiftF0 and RMVPE is where one of them is on the wrong octave or harmonic: a real disagreement that matters for note mapping.

Stability between separators (fast vs high stem, same song and tracker; voicing IoU / pitch agreement):

| tracker | sparse-acoustic | harmonies-reverb | rock-backing-vox | dense-electronic |
|---|---|---|---|---|
| basic-pitch | 0.47 / 0.52 | 0.75 / 0.84 | 0.28 / 0.26 | 0.65 / 0.87 |
| SwiftF0 | 0.44 / 0.77 | 0.93 / 0.87 | 0.55 / 0.70 | 0.63 / 0.82 |
| RMVPE | 0.44 / 0.63 | 0.98 / 0.92 | 0.75 / 0.81 | 0.58 / 0.79 |

The two stems differ a lot (for example sparse-acoustic voicing 0.56 vs 0.31), so most of the variance is the separator, not the tracker. The continuous trackers are the more robust to it when both stems are voiced; basic-pitch note decisions change most.

### Real-time probe (SwiftF0 stream API, 20 ms chunks of 44.1 kHz, 30 s clip)

| tracker | device | p50 ms | p95 ms | p99 ms | max ms | chunks over 20 ms |
|---|---|---|---|---|---|---|
| SwiftF0 stream | cpu | 2.69 | 3.15 | 3.81 | 5.04 | 0 of 1500 |
| SwiftF0 stream | A1000 | 1.72 | 17.49 | 19.75 | 28.21 | 11 of 1500 |
| RMVPE, 1.0 s window re-run per 20 ms | cpu | 160 | 224 | 270 | 366 | all |
| RMVPE, 1.0 s window re-run per 20 ms | A1000 | 85 | 120 | 166 | 172 | all |
| RMVPE, 0.4 s window | cpu | 62 | 97 | 108 | 179 | all |
| RMVPE, 0.4 s window | A1000 | 67 | 70 | 71 | 73 | all |

**What shipped for the real-time path:** the singer's pitch is found in the browser, not on the server: an AudioWorklet runs the McLeod pitch method on the CPU (`frontend/services/pitch-worklet.ts`, [architecture.md](architecture.md)). The SwiftF0 streaming result below was not used for it. Only the offline note mapping uses SwiftF0.

SwiftF0 stream on CPU keeps up with a wide margin; the GPU is worse (launch and transfer latency per tiny chunk, tail spikes) and also had one frame-level mismatch with offline of up to 249 Hz, so use CPU. The CPU stream matches offline output to 2e-5 Hz. RMVPE cannot be run per 20 ms chunk even on the GPU; it could only update about every 100 ms with a long recomputed window. The RMVPE rows are an approximation (no streaming API), not a real streaming implementation, and the 0.4 s window changes the estimates, which was not evaluated. Algorithmic latency for SwiftF0 is 160 ms of lookahead plus the chunk size, to be compared against what the scoring UI tolerates.

CPU vs GPU outputs: SwiftF0 flips voicing on 0.05% of frames and pitch on under 1% of voiced frames between them; RMVPE confidences differ by under 0.0005, with occasional octave-type pitch flips.

## Note segmentation (implemented in `notes_service`)

`notes_service` (called `basicpitch_service` when this was written) now uses SwiftF0 + `note_segmenter.py` (numpy only) instead of basic-pitch; MIDI is written with `mido`. `basic-pitch`, `pretty-midi`, TensorFlow and the `setuptools<81` pin are gone from the service. Notes are `{pitch (MIDI), start, duration}` JSON plus a type-1 MIDI file at 120 bpm, as before.

Parameters (`SegmenterParams`, defaults tuned for vocals at SwiftF0's 16 ms hop):

| Parameter | Default | Effect |
|---|---|---|
| `confidence_threshold` | 0.5 | voiced if SwiftF0 confidence >= this |
| `median_frames` | 5 (~80 ms) | median filter on fractional MIDI within a voiced run; kills octave blips and one-frame outliers |
| `split_semitones` / `split_frames` | 0.8 / 4 (~64 ms) | a note splits when 4 consecutive frames are >0.8 st from the note's running median; this hysteresis keeps vibrato (+/-0.5 st, 5-7 Hz) inside one note |
| `min_note_s` | 0.08 | shorter notes are dropped; also removes the staircase fragments of a glide, leaving the stable notes at each end |
| `max_gap_s` | 0.06 | unvoiced gaps this short are bridged, and same-pitch neighbours this close are merged |
| `fmin_hz` / `fmax_hz` | 46.875 / 2093.75 | SwiftF0's range |

Note pitch is `round(median of the note's smoothed frames)`. Vibrato deeper than about +/-0.8 st, or very fast runs of short notes (under 80 ms), will not segment correctly.

### Old (basic-pitch ONNX) vs new on the 8 local vocal stems

Run on the same stems as above (30 s each, not included). `agree F1` = note-level F-measure of new against old (pitch within 1 semitone, onsets within 100 ms; "exact" = same MIDI number, 50 ms). `f0 support` = share of a note's frames whose SwiftF0 f0 is within 0.5 st of the note's pitch. **That metric is computed from SwiftF0's own f0 track, so it is circular for the new notes and flatters them; it is shown only because it is the one thing the notes can be checked against.** Neither column is accuracy.

| stem (fast / high) | notes old / new | agree F1 loose (exact) | f0 support old / new |
|---|---|---|---|
| dense-electronic | 61 / 37, 43 / 39 | 0.47 (0.41), 0.51 (0.49) | 0.69 / 0.92, 0.72 / 0.84 |
| harmonies-reverb | 136 / 82, 128 / 83 | 0.33 (0.19), 0.32 (0.19) | 0.37 / 0.76, 0.32 / 0.75 |
| rock-backing-vox | 180 / 42, 30 / 28 | 0.14 (0.06), 0.24 (0.21) | 0.11 / 0.68, 0.63 / 0.74 |
| sparse-acoustic | 104 / 62, 35 / 25 | 0.40 (0.34), 0.53 (0.43) | 0.39 / 0.90, 0.46 / 0.90 |

Test audio `guitar-open-strings.mp3` (reference MIDI of six notes, one per second): new gives exactly the six notes with onsets within 20 ms; basic-pitch gives 11 (the six plus spurious or split ones, which the old test filtered out in code).

Reading: on clean stems the two largely agree (F1 0.4-0.5 loose, onset and octave choices differ); on stems with backing vocals and reverb they disagree heavily, and the new pipeline emits roughly 40-75% fewer, longer notes (rock-backing-vox fast: 180 vs 42). Whether the extra basic-pitch notes were real backing vocals or junk is not known without a reference; the new notes follow the strongest SwiftF0 f0 track. Speed: about 0.13 s per 30 s stem on CPU for SwiftF0 + segmentation (basic-pitch ONNX about 0.3 s).

## Still unknown

- Real accuracy on these voices: needs a hand-annotated or note-aligned reference (for example the song's MIDI or a few annotated clips). Everything on real stems here is agreement, not correctness.
- The right voicing thresholds (especially RMVPE 0.03) and whether lead-vs-backing-vocal gating is needed; harmonies-reverb is tracked as 90%+ voiced.
- Note segmentation quality against a real reference: implemented for SwiftF0 (below), but only compared to basic-pitch, not to ground truth. RMVPE segmentation is not implemented.
- Low-pitch behaviour of SwiftF0 on real male vocals (synthetic pure tones failed below about 330 Hz).
- Real-time end-to-end budget: the separator for live use (the stems here are offline separations), device audio latency, and the 160 ms lookahead against the scoring UI. Only the tracker was measured, and only on a quiet machine.
- GPU timings were taken with the GPU otherwise idle; concurrent separation will change the RMVPE and GPU-stream numbers.
- 4 stems of 30 s, 3 repeats, one machine; only small sample, no confidence intervals.

## Reproducing

```bash
# venvs (python 3.11): swift-f0[audio]; rmvpe-onnx; basic-pitch[tf] with numpy<2; basic-pitch --no-deps + onnxruntime-gpu
# GPU builds also need nvidia-cudnn-cu13 nvidia-cublas nvidia-cuda-runtime nvidia-cufft nvidia-curand nvidia-cuda-nvrtc
python prototypes/pitch/compare.py run --tracker swiftf0 --device cpu --audio-root <dir with fast/ and high/> --out results
python prototypes/pitch/compare.py stream --tracker swiftf0 --device cpu --out results
python prototypes/pitch/compare.py report --out results --markdown results/report.md
```
