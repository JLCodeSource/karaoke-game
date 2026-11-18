import asyncio
import json

from swiftf0_melody import detect_notes, notes_to_json


async def extract_melody(vocals_audio_path: str, output_json_path: str) -> list[dict[str, int | float]]:
    """
    Extracts melody notes with SwiftF0 + note segmentation and writes them as JSON.
    """
    print(f"Extracting melody from {vocals_audio_path}")
    try:
        notes = await asyncio.to_thread(detect_notes, vocals_audio_path)
        extracted_notes = notes_to_json(notes)

        with open(output_json_path, "w", encoding="utf-8") as f:  # noqa: ASYNC230
            json.dump(extracted_notes, f, ensure_ascii=False, indent=4)

        print(f"Finished extracting melody and saving to {output_json_path}")
        return extracted_notes
    except Exception as e:
        print(f"Error during melody extraction: {e}")
        raise
