# Lyric alignment

Stored lyrics are often only roughly timed (or timed to another recording). `POST /api/v1/songs/{id}/align-lyrics`
(API key) aligns each line, and the words in it, to the separated vocal stem and stores the result beside the lyrics.

- Stored as `{id}.aligned.json` in `karaoke-lyrics`; `{id}.json` (the original) is never touched. Reprocessing a song
  drops the alignment (the stem changes). `DELETE` on the same path discards it.
- `GET /songs/{id}` then returns the aligned lines as `lyrics`, with `lyrics_aligned: true` and per-word times in
  `lyric_words`. `?aligned=false` returns the original. `/data/lyrics/{id}` is always the original.
- The player shows "Lyrics are timed to the vocals"; the per-song offset and the Lyrics −/+ nudge still apply on top.
- Needs lyrics and a vocal stem (409 otherwise). The stem is decoded with ffmpeg.
- A result that squeezes more than a quarter of the lines under 0.1 s is refused (409), and the original times stay.

## Word timing from LRCLIB

`POST /api/v1/songs/{id}/lrclib-words` (API key) looks the song up on LRCLIB by its title, artist and length. When the
best record has word timing (`hasWordSync`, the `lyricsfile` YAML's `lines[].words[].start_ms`; a word lasts until the
next starts) it is stored as `{id}.words.json` beside the lyrics (the original is kept; `DELETE` discards it; it
survives reprocessing). Without word timing the call is 404 and the line timing from the ordinary lookup stays.
Needs `ENRICH_ONLINE` (503 when off); same User-Agent and `Retry-After` handling as the other lookups.

- `GET /songs/{id}` returns those lines and words (`lyric_words`) until the song is aligned; the player highlights
  each word at its time.
- Aligning a song that has them starts from LRCLIB's lines, and the words keep their uneven spacing inside each line
  (moved with it) instead of the letter-count spread below.

## Words and notes (`GET /songs/{id}/lyric-notes`)

Which note(s) each timed word is sung on, for per-note lyric display and word-level scoring.

- **Not stored: derived on request** from what is already stored, so it always follows a melody correction, a new
  alignment or a changed lyric offset, and there is no second copy to keep in step. The cost is a few hundred words
  against a few hundred notes.
- **Input:** the aligned words, else LRCLIB's (`source` says which); the corrected notes, else the extracted ones;
  the song's lyric offset is added to the word times. 409 when the song has no word timing or no notes yet, 404 for
  an unknown song.
- **Rule:** a note belongs to the one word it overlaps most (the earlier word on a tie) and to none if it overlaps no
  word, so a note is never sung twice. A word's notes are listed in time order; a word with no note has none.
- **Syllable per note:** each word has one syllable per note. A word on several notes is cut at the gaps between its
  vowel groups (`hello` on two notes is `hel`, `lo`); notes beyond the available pieces hold the last syllable and
  carry empty text (`la` on three notes is `la`, ``, ``). This is a rough guess, not a hyphenation dictionary.
- **Shape:** `{song_id, source, words: [{text, start, duration, line, notes: [note index], syllables: [{text, note}]}]}`.
  `note` and `notes` index into `melody_notes` of `GET /songs/{id}`; `line` indexes its `lyrics`.
- Code: `karaoke_app/word_notes.py`.

## Method (`shared/utils/lyric_align.py`, numpy only)

1. Vocal activity envelope (10 ms frames, adaptive threshold between the stem's noise floor and peak).
2. One global shift (±30 s) by cross-correlating the lines with the activity.
3. Each line moves up to ±2 s on its own, scored by activity inside minus activity just outside; lines never overlap.
4. Edges snap to the nearest vocal onset/offset within 0.6 s.
5. Words share the line's span in proportion to their letters.

Word times are therefore an estimate, not phoneme alignment. `confidence` is the share of the singing inside a line.

## Survey (4 GB GPU, permissive licences)

| Option | Licence | Verdict |
|---|---|---|
| This envelope aligner | AGPL (ours) | Chosen: no model, ~0.2 s for a 4 min song on CPU, fixes the usual fault (lines in the wrong place) |
| torchaudio `MMS_FA` / wav2vec2 CTC | BSD / CC-BY-NC weights (MMS) | Real word alignment, but needs torch and ~1 GB in the API image, and MMS weights are non-commercial; a later option for word timing |
| WhisperX / stable-ts (Whisper) | BSD / MIT, MIT weights | Good, but a second model on the GPU the separator uses; heavy for sung vowels |
| Montreal Forced Aligner | MIT | Speech-trained, needs dictionaries and Kaldi |
| aeneas | AGPL | Text-to-speech based, poor on singing |

## Benchmark

Synthesised voice only (`karaoke_app/tests/test_lyric_align.py`): known offsets of −3.2…+1.9 s are recovered within
0.1 s and line starts land within 0.15 s; a 4 minute, 60-line song with lyrics 1.3 s early aligns in 0.22 s (mean
error 10 ms). **Not measured on real songs**: that needs the separator's output for the user's own songs; none were
run here.
