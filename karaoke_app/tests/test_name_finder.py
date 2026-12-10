"""Candidates for a placeholder name from what sits around the file, and their ranking (name_finder.py)."""

from name_finder import (
    Candidate,
    CueTrack,
    NameItem,
    PlaylistEntry,
    Sibling,
    context_candidates,
    parse_cue,
    parse_playlist,
    rank_candidates,
)

CUE = """\
PERFORMER "The Paper Lanterns"
TITLE "Harbour Lights"
FILE "disc.flac" WAVE
  TRACK 01 AUDIO
    TITLE "Blue Harbour"
    INDEX 01 00:00:00
  TRACK 02 AUDIO
    TITLE "Slow Tide"
    PERFORMER "Marlow Quartet"
    INDEX 01 03:35:00
"""

M3U = """\
#EXTM3U
#EXTINF:215,The Paper Lanterns - Blue Harbour
music/Track 01.mp3
#EXTINF:187,Slow Tide
Track 02.mp3
Track 03.mp3
"""


def item(
    filename: str = "Track 02.mp3",
    title: str | None = "Track 02",
    folder_name: str = "",
    siblings: tuple[Sibling, ...] = (),
    playlists: tuple[tuple[str, str], ...] = (),
) -> NameItem:
    return NameItem(filename, title, None, None, 187.0, folder_name, siblings, playlists)


def test_a_cue_sheet_gives_each_track_its_title_and_performer() -> None:
    assert parse_cue(CUE) == [
        CueTrack(1, "Blue Harbour", "The Paper Lanterns"),
        CueTrack(2, "Slow Tide", "Marlow Quartet"),
    ]


def test_a_playlist_gives_each_entry_its_file_name_and_extinf_name() -> None:
    assert parse_playlist(M3U) == [
        PlaylistEntry("Track 01.mp3", "Blue Harbour", "The Paper Lanterns", 215.0),
        PlaylistEntry("Track 02.mp3", "Slow Tide", None, 187.0),
        PlaylistEntry("Track 03.mp3", None, None, None),
    ]


def test_the_cue_sheet_track_with_the_files_number_is_a_candidate() -> None:
    found = context_candidates(item(playlists=(("disc.cue", CUE),)))
    assert [(c.title, c.artist, c.source) for c in found] == [("Slow Tide", "Marlow Quartet", "cue")]


def test_the_playlist_entry_with_the_files_name_is_a_candidate() -> None:
    found = context_candidates(item("Track 01.mp3", title="Track 01", playlists=(("mix.m3u", M3U),)))
    assert [(c.title, c.artist, c.source, c.length) for c in found] == [
        ("Blue Harbour", "The Paper Lanterns", "playlist", 215.0)
    ]


def test_siblings_and_the_folder_name_supply_a_missing_artist_for_a_real_title() -> None:
    siblings = (
        Sibling("a.mp3", "Blue Harbour", "The Paper Lanterns", "Harbour Lights"),
        Sibling("b.mp3", "Slow Tide", "The Paper Lanterns", "Harbour Lights"),
        Sibling("c.mp3", "Odd One", "Someone Else", "Harbour Lights"),
    )
    found = context_candidates(item("Glass Tower.mp3", title="Glass Tower", siblings=siblings))
    assert [(c.title, c.artist, c.source) for c in found] == [("Glass Tower", "The Paper Lanterns", "folder")]


def test_a_folder_named_artist_dash_album_supplies_the_artist() -> None:
    found = context_candidates(item("Glass Tower.mp3", title="Glass Tower", folder_name="Marlow Quartet - Night Shift"))
    assert [(c.title, c.artist) for c in found] == [("Glass Tower", "Marlow Quartet")]


def test_nothing_around_the_file_means_no_candidates() -> None:
    assert context_candidates(item()) == []


def test_candidates_are_ranked_by_score_with_a_length_mismatch_counting_against_them() -> None:
    sure_but_wrong_length = Candidate("Slow Tide", "A", "fingerprint", 0.95, length=300.0)
    fair_and_right_length = Candidate("Slow Tide", "B", "fingerprint", 0.8, length=188.0)
    unknown_length = Candidate("Other", "C", "cue", 0.9)
    ranked = rank_candidates([sure_but_wrong_length, fair_and_right_length, unknown_length], 187.0)
    assert [c.artist for c in ranked] == ["C", "B", "A"]


def test_the_same_title_and_artist_from_two_sources_is_listed_once_with_the_better_score() -> None:
    ranked = rank_candidates(
        [Candidate("Slow Tide", "Marlow Quartet", "cue", 0.7), Candidate("slow tide", "marlow quartet", "fingerprint", 0.9)],
        None,
    )
    assert [(c.source, c.score) for c in ranked] == [("fingerprint", 0.9)]


def test_a_cue_sheet_is_no_help_to_a_file_whose_number_is_unknown() -> None:
    assert context_candidates(item("Glass Tower.mp3", title="Glass Tower", playlists=(("disc.cue", CUE),))) == []


def test_the_file_name_gives_the_track_number_when_the_title_does_not() -> None:
    found = context_candidates(item("02 Slow.mp3", title="Slow", playlists=(("disc.cue", CUE),)))
    assert [(c.title, c.artist) for c in found] == [("Slow Tide", "Marlow Quartet")]


def test_a_cue_track_with_no_performer_takes_the_files_own_artist() -> None:
    cue = 'TRACK 02 AUDIO\n  TITLE "Slow Tide"\n'
    base = item(playlists=(("d.cue", cue),))
    found = context_candidates(NameItem(base.filename, base.title, "The Paper Lanterns", None, 187.0, "", (), base.playlists))
    assert [(c.title, c.artist) for c in found] == [("Slow Tide", "The Paper Lanterns")]


def test_a_cue_track_with_no_performer_anywhere_is_no_candidate() -> None:
    assert context_candidates(item(playlists=(("d.cue", 'TRACK 02 AUDIO\n  TITLE "Slow Tide"\n'),))) == []


def test_the_folders_artist_needs_most_of_the_siblings_to_agree() -> None:
    split = (Sibling("a.mp3", "A", "One", None), Sibling("b.mp3", "B", "Two", None))
    assert context_candidates(item("Glass Tower.mp3", title="Glass Tower", siblings=split)) == []


def test_a_real_title_with_a_real_artist_needs_no_folder_candidate() -> None:
    named = NameItem("Glass Tower.mp3", "Glass Tower", "Marlow Quartet", None, 187.0, "A - B")
    assert context_candidates(named) == []
