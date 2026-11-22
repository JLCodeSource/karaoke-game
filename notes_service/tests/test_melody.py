import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from unittest.mock import patch

import pytest

from melody import extract_melody
from note_segmenter import Note


@pytest.mark.mock
@pytest.mark.asyncio
async def test_extract_melody_success(tmp_path: Path) -> None:
    """Test successful melody extraction."""
    mock_notes = [Note(60, 0.0, 1.0), Note(62, 1.0, 2.0)]

    vocals_audio_path = "test_audio.wav"
    output_json_path = os.path.join(tmp_path, "output.json")

    with patch("melody.detect_notes", return_value=mock_notes):
        result = await extract_melody(vocals_audio_path, output_json_path)

        # Assertions
        assert result == [{"pitch": 60, "start": 0.0, "duration": 1.0}, {"pitch": 62, "start": 1.0, "duration": 1.0}]

        with open(output_json_path, encoding="utf-8") as f:  # noqa: ASYNC230
            json_data = json.load(f)
            assert json_data == result


@pytest.mark.mock
@pytest.mark.asyncio
async def test_extract_melody_error() -> None:
    """Test error during melody extraction."""
    vocals_audio_path = "test_audio.wav"
    output_json_path = "output.json"

    with patch("melody.detect_notes", side_effect=Exception("Mocked error")):  # noqa: SIM117
        with pytest.raises(Exception, match="Mocked error"):
            await extract_melody(vocals_audio_path, output_json_path)


@pytest.mark.data
@pytest.mark.asyncio
async def test_extract_melody_guitar_open_strings(tmp_path: Path, open_strings_wav: Path) -> None:
    """Test extracting the melody of the synthesised guitar open strings clip."""
    midi_file_path = str(open_strings_wav)
    output_json_path = os.path.join(tmp_path, "output.json")

    # Expected notes for guitar open strings
    expected_notes = [
        {"pitch": 40, "start": 0.0, "duration": 1.0},  # E2
        {"pitch": 45, "start": 1.0, "duration": 1.0},  # A2
        {"pitch": 50, "start": 2.0, "duration": 1.0},  # D3
        {"pitch": 55, "start": 3.0, "duration": 1.0},  # G3
        {"pitch": 59, "start": 4.0, "duration": 1.0},  # B3
        {"pitch": 64, "start": 5.0, "duration": 1.0},  # E4
    ]

    # Call the function
    result = await extract_melody(midi_file_path, output_json_path)

    # Helper function to process notes
    def process_notes(notes: Sequence[Mapping[str, float]]) -> list[dict[str, float]]:
        processed = []
        seen_starts = set()
        for note in sorted(notes, key=lambda x: x["start"]):
            rounded_start = round(note["start"], 1)
            if rounded_start <= 5.0 and rounded_start not in seen_starts and round(note["duration"]) >= 1:
                processed.append({"pitch": note["pitch"], "start": rounded_start, "duration": 1.0})
                seen_starts.add(rounded_start)
        return processed

    # Process the result and JSON data using the helper function
    processed_result = process_notes(result)

    with open(output_json_path, encoding="utf-8") as f:  # noqa: ASYNC230
        json_data = json.load(f)

        # Apply the same conversion logic to the saved JSON data
        processed_json_data = process_notes(json_data)

        # Assertions
        assert processed_result == expected_notes
        assert processed_json_data == processed_result
