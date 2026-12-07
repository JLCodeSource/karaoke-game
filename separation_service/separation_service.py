from separation_command_consumer import SeparationCommandConsumer
from separation_command_handler import SeparationCommandHandler
from separation_event_producer import SeparationEventProducer
from settings import get_settings
from shared.utils.logger import logger
from shared.utils.redpanda import create_redpanda_client

# Global handler instance for the service
handler: SeparationCommandHandler | None = None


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


async def initialize_separation_service() -> SeparationCommandHandler:
    """Initialize the Separation service components without starting the processing loop."""
    global handler

    settings = get_settings()

    # Create Redpanda client
    redpanda_client = create_redpanda_client()

    # Create producer and consumer
    producer = SeparationEventProducer(client=redpanda_client, topic=settings.event_topic)
    consumer = SeparationCommandConsumer(client=redpanda_client, topic=settings.command_topic)

    # Create and store the handler
    handler = SeparationCommandHandler(
        producer=producer,
        consumer=consumer,
        vocal_bucket=settings.vocal_bucket,
        accompaniment_bucket=settings.accompaniment_bucket,
        source_bucket=settings.source_bucket,
        event_topic=settings.event_topic,
        command_topic=settings.command_topic,
        max_concurrent=settings.max_concurrent,
    )

    return handler


async def start_separation_service() -> None:
    """Initialize and start the Separation service components."""
    # Initialize the service
    await initialize_separation_service()

    # Start the command processing loop
    if handler is not None:
        await handler.consume_and_process_commands()
