"""
BasicPitch melody extraction service for the karaoke system.

This module provides melody extraction functionality using SwiftF0 pitch tracking,
converting vocal audio files to MIDI notes and JSON format.
"""

import asyncio
import json
import tempfile
from pathlib import Path

from shared.utils.logger import logger
from shared.utils.minio import MinioClient
from swiftf0_melody import detect_notes, notes_to_json, write_midi


class BasicPitchMelodyExtractor:
    """
    Service for extracting melody notes from vocal audio using SwiftF0 pitch tracking.

    Handles downloading vocal files from MinIO, processing them with SwiftF0 pitch tracking,
    and uploading the resulting MIDI and JSON files back to MinIO.
    """

    def __init__(self, melody_bucket: str, minio_client: MinioClient | None = None) -> None:
        """
        Initialize the BasicPitch separator.

        Args:
            melody_bucket: Name of the MinIO bucket for storing melody files
            minio_client: MinIO client instance (optional, creates new if not provided)
        """
        self.melody_bucket = melody_bucket
        self.minio_client = minio_client or MinioClient()
        logger.info(f"Initialized BasicPitch separator with melody bucket: {melody_bucket}")

    async def extract_melody(
        self,
        song_id: str,
        vocals_path: str,
        output_bucket: str | None = None,
    ) -> dict[str, str | list[dict[str, float | int]]]:
        """
        Extract melody from vocal audio and save as MIDI and JSON files.

        Args:
            song_id: Unique identifier for the song
            vocals_path: MinIO path to the vocal audio file (e.g., "minio://bucket/song_vocals.mp3")
            output_bucket: Optional override for output bucket

        Returns:
            Dictionary with paths to the generated MIDI and JSON files

        Raises:
            Exception: If melody extraction fails
        """
        bucket_name = output_bucket or self.melody_bucket
        midi_key = f"{song_id}.mid"
        json_key = f"{song_id}.json"

        # Create temporary directory for processing
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_dir_path = Path(temp_dir)

            # Download vocal file from MinIO
            vocals_local_path = temp_dir_path / f"{song_id}_vocals.mp3"
            logger.info(f"Downloading vocals from {vocals_path} to {vocals_local_path}")

            # Parse MinIO path
            if vocals_path.startswith("minio://"):
                path_parts = vocals_path[8:].split("/", 1)  # Remove "minio://" and split
                source_bucket, source_key = path_parts[0], path_parts[1]
            else:
                msg = f"Invalid MinIO path format: {vocals_path}"
                raise ValueError(msg)

            await self.minio_client.download_file(
                bucket_name=source_bucket,
                object_key=source_key,
                file_path=str(vocals_local_path),
            )

            # Extract melody using SwiftF0 pitch tracking
            logger.info(f"Extracting melody from {vocals_local_path}")
            midi_local_path = temp_dir_path / f"{song_id}.mid"
            json_local_path = temp_dir_path / f"{song_id}.json"

            try:
                # SwiftF0 f0 track -> notes (CPU, runs off the event loop)
                notes = await asyncio.to_thread(detect_notes, str(vocals_local_path))
                extracted_notes = notes_to_json(notes)

                with open(json_local_path, "w", encoding="utf-8") as f:  # noqa: ASYNC230
                    json.dump(extracted_notes, f, ensure_ascii=False, indent=4)

                write_midi(notes, midi_local_path)

                logger.info(f"Successfully extracted {len(extracted_notes)} notes")

            except Exception as e:
                logger.error(f"Failed to extract melody: {e}")
                raise

            # Upload files to MinIO
            logger.info(f"Uploading MIDI file to {bucket_name}/{midi_key}")
            await self.minio_client.upload_file(
                bucket_name=bucket_name,
                object_key=midi_key,
                file_path=str(midi_local_path),
            )

            logger.info(f"Uploading JSON file to {bucket_name}/{json_key}")
            await self.minio_client.upload_file(
                bucket_name=bucket_name,
                object_key=json_key,
                file_path=str(json_local_path),
            )

            # Return MinIO paths
            midi_minio_path = f"minio://{bucket_name}/{midi_key}"
            json_minio_path = f"minio://{bucket_name}/{json_key}"

            logger.info(f"Melody extraction complete: MIDI={midi_minio_path}, JSON={json_minio_path}")

            return {
                "midi_file": midi_minio_path,
                "json_file": json_minio_path,
                "melody": extracted_notes,
            }

    async def check_melody_files_exist(self, song_id: str, bucket_name: str | None = None) -> bool:
        """
        Check if melody files already exist for a song.

        Args:
            song_id: Unique identifier for the song
            bucket_name: Optional bucket name override

        Returns:
            True if both MIDI and JSON files exist
        """
        bucket = bucket_name or self.melody_bucket
        midi_key = f"{song_id}.mid"
        json_key = f"{song_id}.json"

        try:
            midi_exists = await self.minio_client.object_exists(bucket, midi_key)
            json_exists = await self.minio_client.object_exists(bucket, json_key)
            return midi_exists and json_exists
        except Exception:
            return False
