"""
Stem separator for the Karaoke System.

Provides functionality to separate audio into vocal and accompaniment parts (default model: spleeter:2stems).
"""

import asyncio
import os
import tempfile

import urllib3
from minio.error import MinioException

from separation_engine import SeparationEngine, SeparationError, log_failure
from settings import get_settings
from shared.separation_options import get_option
from shared.utils.logger import logger
from shared.utils.minio import MinioClient


class StemSeparator:
    """
    Audio separator with MinIO integration.

    Separates audio into vocal and accompaniment parts,
    then uploads both parts to MinIO buckets.
    """

    def __init__(
        self,
        vocal_bucket: str | None = None,
        accompaniment_bucket: str | None = None,
        model_name: str = "spleeter:2stems",  # Use full quality 44kHz model for best audio quality
        *,
        use_gpu: bool = True,
        force_cpu: bool = False,  # Force CPU usage if GPU memory is insufficient
    ) -> None:
        """
        Initialize the stem separator.

        Args:
            vocal_bucket: MinIO bucket name for vocal parts (defaults to 'karaoke-vocals')
            accompaniment_bucket: MinIO bucket name for accompaniment parts (defaults to 'karaoke-accompaniment')
            model_name: Spleeter model to use (defaults to 'spleeter:2stems')
        """
        self.vocal_bucket = vocal_bucket or "karaoke-vocals"
        self.accompaniment_bucket = accompaniment_bucket or "karaoke-accompaniment"
        self.model_name = model_name
        self.use_gpu = use_gpu and not force_cpu
        self.force_cpu = force_cpu
        self.minio_client = MinioClient()
        self.separator: SeparationEngine | None = None
        self._bucket_created = False

        # Force CPU mode if requested (must happen before the first model load)
        if self.force_cpu or get_settings().force_cpu:
            os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
            logger.info("Forcing CPU-only mode for audio processing")
            self.use_gpu = False

        # Create buckets synchronously on instantiation
        self._ensure_buckets_exist()

    def _ensure_buckets_exist(self) -> None:
        """Ensure the MinIO buckets exist, creating them if necessary."""
        if not self._bucket_created:
            try:
                # Create vocal bucket
                self.minio_client.create_bucket_sync(self.vocal_bucket)
                # Create accompaniment bucket
                self.minio_client.create_bucket_sync(self.accompaniment_bucket)
                self._bucket_created = True
                logger.info("Created MinIO buckets: %s, %s", self.vocal_bucket, self.accompaniment_bucket)
            except (MinioException, urllib3.exceptions.HTTPError) as e:
                logger.warning("Failed to create MinIO buckets: %s", e)
                # Don't set _bucket_created = True so it can be retried later

    @property
    def buckets_ready(self) -> bool:
        """Whether both output buckets exist (creating them is retried until it works)."""
        return self._bucket_created

    async def separate_audio(self, song_id: str, audio_path: str, quality: str = "high") -> dict[str, str]:
        """
        Separate audio into vocal and accompaniment parts.

        Args:
            song_id: Song ID for the audio file
            audio_path: Path to the input audio file (can be local or MinIO path)
            quality: a separation option of shared/separation_options.py ("high" by default)

        Returns:
            Dictionary with paths to the separated vocals and accompaniment, and to each stem the option keeps

        Raises:
            StemSeparationError: For separation-specific errors
        """
        try:
            logger.info("Starting audio separation for song_id: %s", song_id)

            # Fetch the audio from MinIO if it is a MinIO path
            local_audio_path = await self.get_local_audio_path(audio_path)

            # Create temporary directory for output
            with tempfile.TemporaryDirectory() as temp_dir:
                # Perform separation
                vocal_path, accompaniment_path = await self.perform_separation(song_id, local_audio_path, temp_dir, quality)

                # Upload separated parts to MinIO
                vocal_minio_path = await self.upload_separated_part(
                    song_id, vocal_path, self.vocal_bucket, "vocals", option=quality
                )
                accompaniment_minio_path = await self.upload_separated_part(
                    song_id, accompaniment_path, self.accompaniment_bucket, "accompaniment", option=quality
                )
                result = {
                    "vocals": vocal_minio_path,
                    "accompaniment": accompaniment_minio_path,
                }
                result |= await self.upload_kept_stems(song_id, temp_dir, quality)

            # Clean up temporary files
            await self.cleanup_temp_files([local_audio_path, vocal_path, accompaniment_path])

        except Exception as err:  # any failure becomes this service's own error, with its cause attached
            log_failure(f"Error separating audio for {song_id}", err)
            # an engine error names a stem or a time, never a path, so its reason is kept for the song's status
            reason = str(err) if isinstance(err, SeparationError) else type(err).__name__
            msg = f"Failed to separate audio for song {song_id} ({reason})"
            raise StemSeparationError(msg) from err
        else:
            logger.info("Separated audio for %s into %d parts", song_id, len(result))
            return result

    async def upload_kept_stems(self, song_id: str, directory: str, option: str) -> dict[str, str]:
        """Upload the stems ``option`` keeps (they are left in ``directory``) beside the accompaniment; name -> path."""
        chosen = get_option(option)
        if not chosen.keep_stems:
            return {}
        names = [stem.lower() for stem in chosen.accompaniment_stems]
        return {
            name: await self.upload_separated_part(
                song_id, os.path.join(directory, f"{name}.mp3"), self.accompaniment_bucket, name, option=option
            )
            for name in names
        }

    async def get_local_audio_path(self, audio_path: str) -> str:
        """Get local path to audio file, fetching from MinIO if necessary."""
        if audio_path.startswith("minio://"):
            # Extract bucket and key from MinIO path
            parts = audio_path.replace("minio://", "").split("/")
            if len(parts) >= 2:
                bucket = parts[0]
                key = "/".join(parts[1:])

                # Copy to a temporary file
                with tempfile.NamedTemporaryFile(suffix=os.path.splitext(key)[1] or ".mp3", delete=False) as temp_file:
                    temp_path = temp_file.name

                await self.minio_client.download_file(bucket, key, temp_path)
                logger.info("Fetched %d bytes of audio from MinIO", os.path.getsize(temp_path))
                return temp_path
            msg = "Invalid MinIO path format"
            raise ValueError(msg)
        # Assume it's already a local path
        if not os.path.exists(audio_path):
            msg = "Audio file not found"
            raise FileNotFoundError(msg)
        return audio_path

    @staticmethod
    def _move_to_temp_file(path: str, suffix: str) -> str:
        """Move ``path`` to a new temporary file ending in ``suffix`` that outlives its directory; return its path."""
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temp:
            target = temp.name
        os.replace(path, target)
        return target

    async def perform_separation(self, song_id: str, audio_path: str, temp_dir: str, quality: str = "fast") -> tuple[str, str]:
        """Perform the actual audio separation."""
        logger.info("Performing separation for song_id: %s", song_id)

        if self.separator is None:
            self.separator = SeparationEngine()

        vocal_file, accompaniment_file = await asyncio.to_thread(self.separator.separate, audio_path, temp_dir, quality)

        # Move the results to permanent temporary locations (outside temp_dir)
        vocal_temp_path = self._move_to_temp_file(vocal_file, "_vocals.mp3")
        accompaniment_temp_path = self._move_to_temp_file(accompaniment_file, "_accompaniment.mp3")

        logger.info("Separation complete")
        return vocal_temp_path, accompaniment_temp_path

    async def upload_separated_part(
        self, song_id: str, file_path: str, bucket: str, part_type: str, option: str | None = None
    ) -> str:
        """Upload a separated audio part to MinIO; with ``option``, under the key of that separation option's stems."""
        object_key = f"{song_id}_{option}_{part_type}" if option else f"{song_id}_{part_type}"
        object_key += os.path.splitext(file_path)[1]
        await self.minio_client.upload_file(
            bucket_name=bucket,
            object_key=object_key,
            file_path=file_path,
            metadata={
                "song_id": song_id,
                "part_type": part_type,
                "content_type": "audio/mp3",
                "original_filename": os.path.basename(file_path),
            },
        )
        minio_path = f"minio://{bucket}/{object_key}"
        logger.info("Uploaded %s for %s", part_type, song_id)
        return minio_path

    async def cleanup_temp_files(self, file_paths: list[str]) -> None:
        """Clean up temporary files."""
        for path in file_paths:
            try:
                if os.path.exists(path):
                    os.unlink(path)
                    logger.debug("Cleaned up a temporary file")
            except OSError as e:
                logger.warning("Failed to clean up a temporary file (%s)", type(e).__name__)


class StemSeparationError(SeparationError):
    """Raised for audio separation errors."""
