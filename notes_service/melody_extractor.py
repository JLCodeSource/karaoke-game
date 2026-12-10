"""
Melody extraction service for the karaoke system.

This module provides melody extraction functionality using SwiftF0 pitch tracking,
converting vocal audio files to MIDI notes and JSON format.
"""

import asyncio
import json
import tempfile
from pathlib import Path

from shared.utils.audio_decode import check_length, decode_to_wav, source_duration
from shared.utils.logger import logger
from shared.utils.minio import MinioClient
from swiftf0_melody import detect_notes, notes_to_json, write_midi


class MelodyExtractor:
    """
    Service for extracting melody notes from vocal audio using SwiftF0 pitch tracking.

    Handles downloading vocal files from MinIO, processing them with SwiftF0 pitch tracking,
    and uploading the resulting MIDI and JSON files back to MinIO.
    """

    def __init__(self, melody_bucket: str, minio_client: MinioClient | None = None) -> None:
        """
        Initialize the melody extractor.

        Args:
            melody_bucket: Name of the MinIO bucket for storing melody files
            minio_client: MinIO client instance (optional, creates new if not provided)
        """
        self.melody_bucket = melody_bucket
        self.minio_client = minio_client or MinioClient()
        logger.info("Initialized melody extractor with melody bucket: %s", melody_bucket)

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
            logger.info("Downloading the vocals of %s", song_id)

            source_bucket, source_key = self._split_minio_path(vocals_path)

            await self.minio_client.download_file(
                bucket_name=source_bucket,
                object_key=source_key,
                file_path=str(vocals_local_path),
            )

            # Extract melody using SwiftF0 pitch tracking
            logger.info("Extracting melody for %s", song_id)
            midi_local_path = temp_dir_path / f"{song_id}.mid"
            json_local_path = temp_dir_path / f"{song_id}.json"

            try:
                # SwiftF0 f0 track -> notes (CPU, runs off the event loop)
                readable = await asyncio.to_thread(self._decoded, vocals_local_path, temp_dir_path)
                notes = await asyncio.to_thread(detect_notes, str(readable))
                extracted_notes = notes_to_json(notes)

                text = json.dumps(extracted_notes, ensure_ascii=False, indent=4)
                await asyncio.to_thread(Path(json_local_path).write_text, text, encoding="utf-8")

                write_midi(notes, midi_local_path)

                logger.info("Successfully extracted %s notes", len(extracted_notes))

            except Exception:
                logger.exception("Failed to extract melody")
                raise

            # Upload files to MinIO
            logger.info("Uploading the MIDI file of %s", song_id)
            await self.minio_client.upload_file(
                bucket_name=bucket_name,
                object_key=midi_key,
                file_path=str(midi_local_path),
            )

            logger.info("Uploading the JSON file of %s", song_id)
            await self.minio_client.upload_file(
                bucket_name=bucket_name,
                object_key=json_key,
                file_path=str(json_local_path),
            )

            # Return MinIO paths
            midi_minio_path = f"minio://{bucket_name}/{midi_key}"
            json_minio_path = f"minio://{bucket_name}/{json_key}"

            logger.info("Melody extraction complete for %s", song_id)

            return {
                "midi_file": midi_minio_path,
                "json_file": json_minio_path,
                "melody": extracted_notes,
            }

    @staticmethod
    def _split_minio_path(path: str) -> tuple[str, str]:
        """The bucket and key of a ``minio://bucket/key`` path."""
        if not path.startswith("minio://"):
            msg = f"Invalid MinIO path format: {path}"
            raise ValueError(msg)
        bucket, key = path.removeprefix("minio://").split("/", 1)
        return bucket, key

    @staticmethod
    def _decoded(vocals: Path, work_dir: Path) -> Path:
        """The vocals decoded to a WAV (ffmpeg skips unreadable frames), or as they are if ffmpeg cannot decode them.

        Raises:
            AudioTruncatedError: If the decoded vocals are shorter than the file says.
        """
        decoded = work_dir / "vocals_decoded.wav"
        if not decode_to_wav(vocals, decoded):
            return vocals
        check_length(source_duration(vocals), source_duration(decoded) or 0.0, "vocals")
        return decoded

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

        return await self.minio_client.object_exists(bucket, midi_key) and await self.minio_client.object_exists(
            bucket, json_key
        )
