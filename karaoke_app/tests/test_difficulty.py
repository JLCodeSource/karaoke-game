"""How hard a song is to sing, from its melody notes."""

import pytest

from difficulty import Difficulty, note_name, rate


def notes(pitches: list[int], *, step: float = 0.5, length: float = 0.4) -> list[dict[str, float]]:
    return [{"pitch": p, "start": i * step, "duration": length} for i, p in enumerate(pitches)]


def rated(melody: list[dict[str, float]]) -> Difficulty:
    found = rate(melody)
    assert found is not None
    return found


def test_note_names() -> None:
    assert (note_name(60), note_name(69), note_name(61)) == ("C4", "A4", "C#4")


def test_an_easy_tune_is_one_star() -> None:
    found = rated(notes([60, 62, 64, 62, 60] * 4))
    assert found.stars == 1
    assert (found.lowest, found.highest, found.range_semitones) == ("C4", "E4", 4)
    assert found.notes_per_second == 2.02, "20 notes over 9.9 s"
    assert found.longest_note == 0.4


def test_range_high_notes_speed_and_long_notes_add_stars() -> None:
    wide = rated(notes([48, 55, 60, 67, 72] * 4))  # exactly two octaves, top note C5
    assert wide.range_semitones == 24
    assert wide.stars == 2, "over an octave and a half; C5 is not high"
    high = rated(notes([60, 67, 72, 79] * 5))  # up to G5
    assert (high.range_semitones, high.highest) == (19, "G5")
    assert high.stars == 3, "a wide range and a high top note"
    fast = rated(notes([60, 62] * 40, step=0.15, length=0.1))
    assert fast.notes_per_second > 6
    assert fast.stars == 3, "very fast"
    held = rated(notes([60, 62, 64], step=6, length=5.5))
    assert held.longest_note == 5.5
    assert held.stars == 2, "a long held note"


def test_everything_at_once_tops_out_at_five() -> None:
    hard = [*notes([45, 79] * 30, step=0.12, length=0.1), {"pitch": 76, "start": 20, "duration": 6.0}]
    assert rated(hard).stars == 5


def test_a_stray_note_does_not_stretch_the_range() -> None:
    tune = [*notes([60, 62, 64, 65, 67] * 10), {"pitch": 96, "start": 99, "duration": 0.1}]
    assert rated(tune).highest == "G4", "the top 5% is ignored: a detection glitch is not the song's top note"


def test_no_notes_is_none() -> None:
    assert rate([]) is None
    assert rate([{"pitch": 60, "start": 0, "duration": 0}]) is None


@pytest.mark.asyncio
async def test_songs_finished_before_ratings_are_rated_once() -> None:
    from fakes import FakeCatalog

    from catalog import SongDoc
    from difficulty import rate_unrated

    class Melodies:
        def __init__(self, by_song: dict[str, list[dict[str, float]]]) -> None:
            self.by_song = by_song

        async def get_melody(self, song_id: str) -> list[dict[str, float]] | None:
            return self.by_song.get(song_id)

    catalog = FakeCatalog()
    await catalog.add("11111111-1111-1111-1111-111111111111", SongDoc(title="a"), status="completed")
    await catalog.add("22222222-2222-2222-2222-222222222222", SongDoc(title="b"), status="processing")
    await catalog.add("33333333-3333-3333-3333-333333333333", SongDoc(title="c"), status="completed")  # no melody yet
    store = Melodies({"11111111-1111-1111-1111-111111111111": notes([60, 64, 67])})
    assert await rate_unrated(store, catalog) == 1
    rated_song = catalog.songs["11111111-1111-1111-1111-111111111111"].doc.difficulty
    assert rated_song is not None
    assert rated_song["stars"] == 1
    assert catalog.songs["22222222-2222-2222-2222-222222222222"].doc.difficulty is None
    assert await rate_unrated(store, catalog) == 0, "already rated"
