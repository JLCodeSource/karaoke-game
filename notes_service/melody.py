import asyncio
import json
from pathlib import Path

from shared.utils.logger import logger
from swiftf0_melody import detect_notes, notes_to_json


async def extract_melody(vocals_audio_path: str, output_json_path: str) -> list[dict[str, int | float]]:
    """
    Extracts melody notes with SwiftF0 + note segmentation and writes them as JSON.
    """
    logger.info("Extracting melody from %s", vocals_audio_path)
    notes = await asyncio.to_thread(detect_notes, vocals_audio_path)
    extracted_notes = notes_to_json(notes)
    text = json.dumps(extracted_notes, ensure_ascii=False, indent=4)
    await asyncio.to_thread(Path(output_json_path).write_text, text, encoding="utf-8")
    logger.info("Finished extracting melody and saving to %s", output_json_path)
    return extracted_notes
