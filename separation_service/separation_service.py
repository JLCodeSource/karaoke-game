import functools
import os
import subprocess
import tempfile
import warnings

from separation_command_consumer import SeparationCommandConsumer
from separation_command_handler import SeparationCommandHandler
from separation_engine import SeparationEngine, SeparationError
from separation_event_producer import SeparationEventProducer
from shared.config import (
    ACCOMPANIMENT_BUCKET,
    AUDIO_COMMANDS_TOPIC,
    SEPARATED_EVENTS_TOPIC,
    SOURCE_BUCKET,
    VOCALS_BUCKET,
)
from shared.utils.logger import logger
from shared.utils.redpanda import create_redpanda_client

# Global handler instance for the service
handler: SeparationCommandHandler | None = None

# Kept for existing callers and tests

# Global separation engine instance


async def cleanup_separation_service() -> None:
    """Clean up the global service handler and its connections."""
    global handler
    if handler is not None:
        try:
            # Disconnect the producer and consumer
            if hasattr(handler, "producer") and handler.producer and hasattr(handler.producer, "disconnect"):
                await handler.producer.disconnect()

            if hasattr(handler, "consumer") and handler.consumer and hasattr(handler.consumer, "disconnect"):
                await handler.consumer.disconnect()

            logger.info("Separation service cleaned up successfully")
        except Exception:  # stopping must finish even if a connection will not close cleanly
            logger.exception("Error during service cleanup")
        finally:
            handler = None


@functools.cache
def _get_separator() -> SeparationEngine:
    """The separation engine, created on first use (one per process)."""
    if os.getenv("FORCE_CPU_MODE", "false").lower() == "true":
        os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
        logger.info("CPU-only mode enabled for the separation service")
    return SeparationEngine()


def _convert_wav_to_mp3(wav_path: str, mp3_path: str) -> None:
    """
    Convert WAV file to MP3 format.

    .. deprecated:: 0.1.0
        This function is deprecated. Use StemSeparator for audio processing
        which handles format conversion internally.
    """
    warnings.warn(
        "_convert_wav_to_mp3 is deprecated. Use StemSeparator for audio processing.", DeprecationWarning, stacklevel=2
    )
    try:
        # Use shell=False for security and specify the command explicitly
        subprocess.run(  # noqa: S603 - ffmpeg with fixed arguments, no shell
            [
                "/usr/bin/ffmpeg",  # Use full path for security
                "-y",  # Overwrite output files
                "-i",
                wav_path,  # Input file
                "-b:a",
                "192k",  # Audio bitrate
                mp3_path,  # Output file
            ],
            check=True,
            capture_output=True,
            text=True,
            shell=False,  # Explicitly disable shell for security
        )
    except subprocess.CalledProcessError as e:
        msg = f"Failed to convert {wav_path} to MP3: {e.stderr}"
        raise RuntimeError(msg) from e


async def separate_vocals(input_audio: str, vocals_output: str, accompaniment_output: str) -> None:
    """
    Separate vocals from accompaniment in an audio file.

    .. deprecated:: 0.1.0
        This function is deprecated. Use StemSeparator.separate_audio() for
        audio processing with proper MinIO integration and error handling.

    Args:
        input_audio: Path to the input audio file
        vocals_output: Path where to save the vocals
        accompaniment_output: Path where to save the accompaniment

    Raises:
        FileNotFoundError: If input file doesn't exist
        FileExistsError: If output files already exist
        SeparationError: For audio processing errors
    """
    warnings.warn(
        "separate_vocals is deprecated. Use StemSeparator.separate_audio() instead.", DeprecationWarning, stacklevel=2
    )
    # Check input file exists
    if not os.path.exists(input_audio):
        msg = f"Input audio file not found: {input_audio}"
        raise FileNotFoundError(msg)

    # Check output files don't exist
    if os.path.exists(vocals_output):
        msg = f"Vocals output file already exists: {vocals_output}"
        raise FileExistsError(msg)
    if os.path.exists(accompaniment_output):
        msg = f"Accompaniment output file already exists: {accompaniment_output}"
        raise FileExistsError(msg)

    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            vocal_file, accompaniment_file = _get_separator().separate(input_audio, temp_dir)
            # Convert to the format implied by each requested output path, as before
            _convert_wav_to_mp3(vocal_file, vocals_output)
            _convert_wav_to_mp3(accompaniment_file, accompaniment_output)

    except Exception as e:
        logger.exception("Error separating vocals from %s", input_audio)
        # Re-raise as SeparationError if it's not already a known exception
        if isinstance(e, FileNotFoundError | FileExistsError):
            raise
        # For other exceptions, wrap in SeparationError
        msg = f"Failed to separate audio: {e}"
        raise SeparationError(msg) from e


async def initialize_separation_service() -> SeparationCommandHandler:
    """Initialize the Separation service components without starting the processing loop."""
    global handler

    # Get configuration from environment variables
    vocal_bucket = os.getenv("VOCAL_BUCKET", VOCALS_BUCKET)
    accompaniment_bucket = os.getenv("ACCOMPANIMENT_BUCKET", ACCOMPANIMENT_BUCKET)
    event_topic = os.getenv("SEPARATED_EVENT_TOPIC", SEPARATED_EVENTS_TOPIC)
    command_topic = os.getenv("AUDIO_COMMAND_TOPIC", AUDIO_COMMANDS_TOPIC)
    max_concurrent = int(os.getenv("MAX_CONCURRENT_SEPARATIONS", "5"))

    # Create Redpanda client
    redpanda_client = create_redpanda_client()

    # Create producer and consumer
    producer = SeparationEventProducer(client=redpanda_client, topic=event_topic)
    consumer = SeparationCommandConsumer(client=redpanda_client, topic=command_topic)

    # Create and store the handler
    handler = SeparationCommandHandler(
        producer=producer,
        consumer=consumer,
        vocal_bucket=vocal_bucket,
        accompaniment_bucket=accompaniment_bucket,
        source_bucket=os.getenv("SOURCE_BUCKET", SOURCE_BUCKET),
        event_topic=event_topic,
        command_topic=command_topic,
        max_concurrent=max_concurrent,
    )

    return handler


async def start_separation_service() -> None:
    """Initialize and start the Separation service components."""
    # Initialize the service
    await initialize_separation_service()

    # Start the command processing loop
    if handler is not None:
        await handler.consume_and_process_commands()
