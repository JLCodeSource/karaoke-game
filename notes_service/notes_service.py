"""
Notes service for melody extraction in the karaoke system.

This module provides the main service entry point for Notes melody extraction,
initializing all components and starting the command processing loop.
"""

import os

from notes_command_consumer import NotesCommandConsumer
from notes_command_handler import NotesCommandHandler
from notes_event_producer import NotesEventProducer
from shared.config import AUDIO_COMMANDS_TOPIC, MELODY_BUCKET, MELODY_EVENTS_TOPIC, VOCALS_BUCKET
from shared.utils.logger import logger
from shared.utils.redpanda import create_redpanda_client

# Global handler instance for the service
handler: NotesCommandHandler | None = None


async def initialize_notes_service() -> NotesCommandHandler:
    """
    Initialize the Notes service components without starting the processing loop.

    Returns:
        The initialized NotesCommandHandler instance
    """
    global handler

    # Get configuration from environment variables
    melody_bucket = os.getenv("MELODY_BUCKET", MELODY_BUCKET)
    vocal_bucket = os.getenv("VOCAL_BUCKET", VOCALS_BUCKET)
    event_topic = os.getenv("MELODY_EVENT_TOPIC", MELODY_EVENTS_TOPIC)
    command_topic = os.getenv("AUDIO_COMMAND_TOPIC", AUDIO_COMMANDS_TOPIC)
    max_concurrent = int(os.getenv("MAX_CONCURRENT_MELODY_EXTRACTIONS", "3"))

    logger.info("Initializing Notes service with configuration:")
    logger.info(f"  Melody bucket: {melody_bucket}")
    logger.info(f"  Vocal bucket: {vocal_bucket}")
    logger.info(f"  Event topic: {event_topic}")
    logger.info(f"  Command topic: {command_topic}")
    logger.info(f"  Max concurrent: {max_concurrent}")

    # Create Redpanda client
    redpanda_client = create_redpanda_client()

    # Create producer and consumer
    producer = NotesEventProducer(client=redpanda_client, topic=event_topic)
    consumer = NotesCommandConsumer(client=redpanda_client, topic=command_topic)

    # Create and store the handler
    handler = NotesCommandHandler(
        producer=producer,
        consumer=consumer,
        melody_bucket=melody_bucket,
        vocal_bucket=vocal_bucket,
        event_topic=event_topic,
        command_topic=command_topic,
        max_concurrent=max_concurrent,
    )

    logger.info("Notes service initialized successfully")
    return handler


async def start_notes_service() -> None:
    """
    Initialize and start the Notes service components.

    This function will:
    1. Initialize all service components
    2. Start the command processing loop
    3. Run indefinitely until interrupted
    """
    logger.info("Starting Notes service...")

    try:
        # Initialize the service
        if handler is None:
            await initialize_notes_service()

        # Start the command processing loop
        if handler is not None:
            logger.info("Notes service started. Listening for EXTRACT_MELODY commands...")
            await handler.consume_and_process_commands()
        else:
            logger.error("Failed to initialize Notes handler")
            msg = "Notes handler initialization failed"
            raise RuntimeError(msg)

    except KeyboardInterrupt:
        logger.info("Notes service interrupted by user")
    except Exception as e:
        logger.error(f"Notes service error: {e}")
        raise
    finally:
        logger.info("Notes service shutting down")


async def extract_melody_standalone(song_id: str, vocals_path: str) -> dict[str, str | list[dict[str, float | int]]]:
    """
    Standalone melody extraction function for testing or direct usage.

    Args:
        song_id: Unique identifier for the song
        vocals_path: MinIO path to the vocal audio file

    Returns:
        Dictionary with paths to generated files
    """
    logger.info(f"Starting standalone melody extraction for song_id: {song_id}")

    # Initialize service components
    service_handler = await initialize_notes_service()

    # Extract melody
    result = await service_handler.extractor.extract_melody(
        song_id=song_id,
        vocals_path=vocals_path,
        output_bucket=service_handler.melody_bucket,
    )

    logger.info(f"Standalone melody extraction completed: {result}")
    return result


# For backwards compatibility and testing
async def extract_melody(song_id: str, vocals_audio_path: str, output_json_path: str) -> list[dict[str, float]]:
    """
    Legacy function for melody extraction (deprecated).

    This function is kept for backwards compatibility but should not be used
    in production. Use the service-based approach instead.
    """
    logger.warning("extract_melody function is deprecated. Use MelodyExtractor.extract_melody() instead.")

    from melody_extractor import MelodyExtractor

    # Use a default melody bucket for backwards compatibility
    extractor = MelodyExtractor(melody_bucket=MELODY_BUCKET)
    _result = await extractor.extract_melody(song_id, vocals_audio_path, output_json_path)

    # Return the extracted notes for backwards compatibility
    # This is a simplified return - in practice you'd need to read the JSON file
    return []  # Placeholder - would need to read from the generated JSON file
