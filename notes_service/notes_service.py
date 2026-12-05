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
    logger.info("  Melody bucket: %s", melody_bucket)
    logger.info("  Vocal bucket: %s", vocal_bucket)
    logger.info("  Event topic: %s", event_topic)
    logger.info("  Command topic: %s", command_topic)
    logger.info("  Max concurrent: %s", max_concurrent)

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

    if handler is None:
        await initialize_notes_service()
    if handler is None:
        msg = "Notes handler initialization failed"
        raise RuntimeError(msg)

    try:
        logger.info("Notes service started. Listening for EXTRACT_MELODY commands...")
        await handler.consume_and_process_commands()
    except KeyboardInterrupt:
        logger.info("Notes service interrupted by user")
    except Exception:
        logger.exception("Notes service error")
        raise
    finally:
        logger.info("Notes service shutting down")
