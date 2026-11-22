"""
Redpanda client for event streaming in the karaoke system.

This module provides a high-level interface for interacting with Redpanda/Kafka
for event-driven communication between microservices.
"""

import asyncio
import json
import os
import time
import uuid
from typing import TYPE_CHECKING, Any

from kafka import KafkaAdminClient, KafkaConsumer, KafkaProducer, TopicPartition
from kafka.admin import NewTopic
from kafka.errors import KafkaConnectionError, TopicAlreadyExistsError

from shared.utils.logger import logger

if TYPE_CHECKING:
    from kafka.consumer.fetcher import ConsumerRecord


class RedpandaClientError(Exception):
    """Base exception for Redpanda client errors."""


class RPConnectionError(RedpandaClientError):
    """Raised when connection to Redpanda fails."""


class MessageSendError(RedpandaClientError):
    """Raised when message sending fails."""


class TopicError(RedpandaClientError):
    """Raised when topic operations fail."""


class RedpandaClient:
    """
    High-level Redpanda client for event streaming.

    Provides async interface for producing and consuming messages,
    with automatic error handling and connection management.
    """

    def __init__(
        self,
        brokers: list[str] | None = None,
        client_id: str | None = None,
        group_id: str | None = None,
        auto_offset_reset: str = "earliest",
        session_timeout_ms: int = 30000,
        request_timeout_ms: int = 40000,
        enable_auto_commit: bool = True,  # noqa: FBT001, FBT002
    ) -> None:
        """
        Initialize Redpanda client.

        Args:
            brokers: List of broker addresses (host:port)
            client_id: Unique client identifier
            group_id: Consumer group ID
            auto_offset_reset: Where to start consuming ('earliest' or 'latest')
            enable_auto_commit: Whether to auto-commit offsets
            session_timeout_ms: Consumer session timeout
            request_timeout_ms: Request timeout for operations
        """
        self.brokers = brokers or self._get_default_brokers()
        self.client_id = client_id or f"karaoke-service-{uuid.uuid4().hex[:8]}"
        self.group_id = group_id
        self.auto_offset_reset = auto_offset_reset
        self.enable_auto_commit = enable_auto_commit
        self.session_timeout_ms = session_timeout_ms
        self.request_timeout_ms = request_timeout_ms

        self._producer: KafkaProducer | None = None
        self._consumer: KafkaConsumer | None = None
        self._admin_client: KafkaAdminClient | None = None
        self._connected = False

        logger.info(f"Initialized Redpanda client {self.client_id} with brokers: {self.brokers}")

    def _get_default_brokers(self) -> list[str]:
        """Get default broker addresses from environment."""
        brokers_env: str = os.getenv("REDPANDA_BROKERS", "redpanda:9092")
        return [broker.strip() for broker in brokers_env.split(",")]

    async def connect(self) -> None:
        """
        Establish connection to Redpanda cluster.

        Raises:
            ConnectionError: If connection fails
        """
        try:
            logger.info(f"Connecting to Redpanda brokers: {self.brokers}")

            # Test connection with admin client
            self._admin_client = KafkaAdminClient(
                bootstrap_servers=self.brokers,
                client_id=self.client_id,
                request_timeout_ms=self.request_timeout_ms,
            )

            # Test the connection
            try:
                cluster_metadata = await asyncio.to_thread(self._admin_client.list_topics)
                logger.info(f"Successfully connected to Redpanda. Topics available: {len(cluster_metadata)}")
                self._connected = True
            except Exception as e:
                error_msg = str(e)
                if "cannot schedule new futures after" in error_msg or "interpreter shutdown" in error_msg:
                    logger.debug("Skipping connection test during shutdown")
                    self._connected = True  # Assume connected for shutdown
                else:
                    raise

        except KafkaConnectionError as e:
            logger.error(f"No Redpanda brokers available: {e}")
            msg = f"Cannot connect to Redpanda brokers: {self.brokers}"
            raise RPConnectionError(msg) from e
        except Exception as e:
            logger.error(f"Failed to connect to Redpanda: {e}")
            msg = f"Redpanda connection failed: {e}"
            raise RPConnectionError(msg) from e

    async def disconnect(self) -> None:
        """Close all connections and clean up resources."""
        logger.info("Disconnecting from Redpanda")

        try:
            if self._producer:
                await asyncio.to_thread(self._producer.close)
                self._producer = None
        except Exception as e:
            error_msg = str(e)
            if "cannot schedule new futures after" in error_msg or "interpreter shutdown" in error_msg:
                logger.debug("Skipping producer close during shutdown")
            else:
                logger.warning(f"Error closing producer: {e}")

        try:
            if self._consumer:
                await asyncio.to_thread(self._consumer.close)
                self._consumer = None
        except Exception as e:
            error_msg = str(e)
            if "cannot schedule new futures after" in error_msg or "interpreter shutdown" in error_msg:
                logger.debug("Skipping consumer close during shutdown")
            else:
                logger.warning(f"Error closing consumer: {e}")

        try:
            if self._admin_client:
                await asyncio.to_thread(self._admin_client.close)
                self._admin_client = None
        except Exception as e:
            error_msg = str(e)
            if "cannot schedule new futures after" in error_msg or "interpreter shutdown" in error_msg:
                logger.debug("Skipping admin client close during shutdown")
            else:
                logger.warning(f"Error closing admin client: {e}")

        self._connected = False
        logger.info("Successfully disconnected from Redpanda")

    async def is_connected(self) -> bool:
        """Check if client is connected to Redpanda."""
        return self._connected

    async def _ensure_admin_client(self) -> None:
        """Ensure the admin client is available, connecting if necessary."""
        if not self._admin_client:
            logger.warning("Admin client not available, attempting to connect...")
            await self.connect()
            if not self._admin_client:
                msg = "Failed to initialize admin client"
                raise RPConnectionError(msg)

    def _get_producer(self) -> KafkaProducer:
        """Get or create producer instance."""
        if not self._producer:
            self._producer = KafkaProducer(
                bootstrap_servers=self.brokers,
                client_id=self.client_id,
                value_serializer=lambda v: json.dumps(v).encode("utf-8"),
                key_serializer=lambda k: k.encode("utf-8") if k else None,
                acks="all",
                retries=3,
                request_timeout_ms=self.request_timeout_ms,
            )
        return self._producer

    async def send_message(self, topic: str, message: str, key: str, partition: int | None = None) -> bool:
        """
        Send a single message to a topic.

        Args:
            topic: Target topic name
            message: Message content (will be JSON serialized)
            key: Key for partitioning
            partition: Optional specific partition

        Returns:
            True if message sent successfully

        Raises:
            MessageSendError: If sending fails
        """
        try:
            producer = self._get_producer()

            # Prepare message
            message_data = {"content": message, "timestamp": int(time.time() * 1000), "client_id": self.client_id}

            # Send message
            try:
                future = await asyncio.to_thread(producer.send, topic, value=message_data, key=key, partition=partition)

                # Wait for confirmation
                record_metadata = await asyncio.to_thread(future.get, timeout=10)

                logger.debug(f"Message sent to {topic} partition {record_metadata.partition} offset {record_metadata.offset}")
                return True
            except Exception as e:
                error_msg = str(e)
                if "cannot schedule new futures after" in error_msg or "interpreter shutdown" in error_msg:
                    logger.debug("Skipping message send during shutdown")
                    return False
                raise

        except Exception as e:
            logger.error(f"Failed to send message to topic {topic}: {e}")
            msg = f"Message send failed: {e}"
            raise MessageSendError(msg) from e

    async def send_messages_batch(self, topic: str, messages: list[dict[str, Any]], key_field: str | None = None) -> bool:
        """
        Send multiple messages in a batch.

        Args:
            topic: Target topic name
            messages: List of message dictionaries
            key_field: Field name to use as message key (optional)

        Returns:
            True if all messages sent successfully
        """
        try:
            producer = self._get_producer()

            # Send all messages
            try:
                futures = []
                for message in messages:
                    key = message.get(key_field) if key_field else None
                    message_data = {**message, "timestamp": int(time.time() * 1000), "client_id": self.client_id}

                    future = await asyncio.to_thread(producer.send, topic, value=message_data, key=key)
                    futures.append(future)

                # Wait for all confirmations
                for future in futures:
                    await asyncio.to_thread(future.get, timeout=10)

                logger.info(f"Successfully sent {len(messages)} messages to {topic}")
                return True
            except Exception as e:
                error_msg = str(e)
                if "cannot schedule new futures after" in error_msg or "interpreter shutdown" in error_msg:
                    logger.debug("Skipping batch message send during shutdown")
                    return False
                raise

        except Exception as e:
            logger.error(f"Failed to send batch to topic {topic}: {e}")
            msg = f"Batch send failed: {e}"
            raise MessageSendError(msg) from e

    def _get_consumer(self, topics: list[str], group_id: str | None = None) -> KafkaConsumer:
        """Get or create consumer instance."""
        if not self._consumer:
            # For consumer groups, don't pass topics to constructor - use subscribe() instead
            consumer_topics = [] if (group_id or self.group_id) else topics
            self._consumer = KafkaConsumer(
                *consumer_topics,
                bootstrap_servers=self.brokers,
                client_id=self.client_id,
                group_id=group_id or self.group_id,
                auto_offset_reset=self.auto_offset_reset,
                enable_auto_commit=self.enable_auto_commit,
                session_timeout_ms=self.session_timeout_ms,
                request_timeout_ms=self.request_timeout_ms,
                value_deserializer=lambda v: json.loads(v.decode("utf-8")),
                key_deserializer=lambda k: k.decode("utf-8") if k else None,
            )
        return self._consumer

    async def subscribe(self, topics: list[str], group_id: str | None = None) -> None:
        """
        Subscribe to topics for consumption.

        Args:
            topics: List of topic names to subscribe to
            group_id: Consumer group ID (optional)
        """
        try:
            consumer = self._get_consumer(topics, group_id)
            await asyncio.to_thread(consumer.subscribe, topics)
            logger.info(f"Subscribed to topics: {topics} with group: {group_id or self.group_id}")

        except Exception as e:
            error_msg = str(e)
            # Handle shutdown-related errors gracefully
            if "cannot schedule new futures after" in error_msg or "interpreter shutdown" in error_msg:
                logger.debug("Skipping subscription during shutdown")
                return

            logger.error(f"Failed to subscribe to topics {topics}: {e}")
            msg = f"Subscription failed: {e}"
            raise RedpandaClientError(msg) from e

    async def poll_messages(self, timeout_ms: int = 1000) -> list[dict[str, Any]]:
        """
        Poll for new messages from subscribed topics.

        Args:
            timeout_ms: Maximum time to wait for messages

        Returns:
            List of message dictionaries
        """
        try:
            if not self._consumer:
                return []

            # Poll for messages
            message_batch: dict[TopicPartition, list[ConsumerRecord]] = await asyncio.to_thread(
                self._consumer.poll, timeout_ms=timeout_ms
            )

            messages = []
            for _topic_partition, records in message_batch.items():
                for record in records:
                    message = {
                        "topic": record.topic,
                        "partition": record.partition,
                        "offset": record.offset,
                        "key": record.key,
                        "value": record.value,
                        "timestamp": record.timestamp,
                    }
                    messages.append(message)

            if messages:
                logger.debug(f"Polled {len(messages)} messages")
            else:
                logger.debug("No messages available")

            return messages

        except Exception as e:
            error_msg = str(e)
            # Handle shutdown-related errors gracefully
            if "cannot schedule new futures after" in error_msg or "interpreter shutdown" in error_msg:
                logger.debug("Skipping message polling during shutdown")
                return []

            logger.error(f"Failed to poll messages: {e}")
            msg = f"Message polling failed: {e}"
            raise RedpandaClientError(msg) from e

    async def commit_offsets(self) -> None:
        """Commit current consumer offsets."""
        try:
            if self._consumer:
                await asyncio.to_thread(self._consumer.commit)
                logger.debug("Consumer offsets committed")

        except Exception as e:
            error_msg = str(e)
            # Handle shutdown-related errors gracefully
            if "cannot schedule new futures after" in error_msg or "interpreter shutdown" in error_msg:
                logger.debug("Skipping offset commit during shutdown")
                return

            logger.error(f"Failed to commit offsets: {e}")
            msg = f"Offset commit failed: {e}"
            raise RedpandaClientError(msg) from e

    async def create_topic(self, topic: str, partitions: int = 1, replication_factor: int = 1) -> bool:
        """
        Create a new topic.

        Args:
            topic: Topic name
            partitions: Number of partitions
            replication_factor: Replication factor

        Returns:
            True if topic created successfully
        """
        try:
            if not self._admin_client:
                await self._ensure_admin_client()
            # Ensure admin client is initialized

            if not self._admin_client:
                msg = "Admin client is not initialized"
                raise RPConnectionError(msg)

            new_topic = NewTopic(name=topic, num_partitions=partitions, replication_factor=replication_factor)

            try:
                await asyncio.to_thread(self._admin_client.create_topics, [new_topic])
                logger.info(f"Created topic: {topic} with {partitions} partitions")
                return True
            except Exception as e:
                error_msg = str(e)
                if "cannot schedule new futures after" in error_msg or "interpreter shutdown" in error_msg:
                    logger.debug("Skipping topic creation during shutdown")
                    return False
                raise

        except TopicAlreadyExistsError as e:
            logger.warning(f"Topic {topic} already exists: {e}")
            return True

        except Exception as e:
            logger.error(f"Failed to create topic {topic}: {e}")
            msg = f"Topic creation failed: {e}"
            raise TopicError(msg) from e

    async def delete_topic(self, topic: str) -> bool:
        """
        Delete a topic.

        Args:
            topic: Topic name to delete

        Returns:
            True if topic deleted successfully
        """
        try:
            if not self._admin_client:
                await self._ensure_admin_client()

            if not self._admin_client:
                msg = "Admin client is not initialized"
                raise RPConnectionError(msg)

            try:
                await asyncio.to_thread(self._admin_client.delete_topics, [topic])
                logger.info(f"Deleted topic: {topic}")
                return True
            except Exception as e:
                error_msg = str(e)
                if "cannot schedule new futures after" in error_msg or "interpreter shutdown" in error_msg:
                    logger.debug("Skipping topic deletion during shutdown")
                    return False
                raise

        except Exception as e:
            logger.error(f"Failed to delete topic {topic}: {e}")
            msg = f"Topic deletion failed: {e}"
            raise TopicError(msg) from e

    async def list_topics(self) -> list[str]:
        """
        List all available topics.

        Returns:
            List of topic names
        """
        try:
            if not self._admin_client:
                await self._ensure_admin_client()

            if not self._admin_client:
                msg = "Admin client is not initialized"
                raise RPConnectionError(msg)

            try:
                topics = await asyncio.to_thread(self._admin_client.list_topics)
                return list(topics)
            except Exception as e:
                error_msg = str(e)
                if "cannot schedule new futures after" in error_msg or "interpreter shutdown" in error_msg:
                    logger.debug("Skipping topic listing during shutdown")
                    return []
                raise

        except Exception as e:
            logger.error(f"Failed to list topics: {e}")
            msg = f"Topic listing failed: {e}"
            raise TopicError(msg) from e

    async def topic_exists(self, topic: str) -> bool:
        """
        Check if a topic exists.

        Args:
            topic: Topic name to check

        Returns:
            True if topic exists
        """
        try:
            topics = await self.list_topics()
            return topic in topics

        except Exception:
            return False

    def _cluster_metadata_fallback(self) -> dict[str, Any]:
        """Build cluster metadata from the admin client's cluster view and topic list."""
        admin = self._admin_client
        if admin is None:
            msg = "Admin client is not initialized"
            raise RPConnectionError(msg)
        cluster = admin._manager.cluster  # noqa: SLF001
        controller = cluster.controller
        return {
            "brokers": [{"node_id": b.node_id, "host": b.host, "port": b.port} for b in cluster.brokers()],
            "controller": {"node_id": controller.node_id} if controller else None,
            "topics": admin.list_topics(),
        }

    async def get_cluster_info(self) -> dict[str, Any]:
        """
        Get cluster information.

        Returns:
            Dictionary with cluster metadata
        """
        try:
            if not self._admin_client:
                await self._ensure_admin_client()

            if not self._admin_client:
                msg = "Admin client is not initialized"
                raise RPConnectionError(msg)

            try:
                cluster_metadata = await asyncio.to_thread(self._admin_client.describe_cluster)
            except KeyError:
                # kafka-python 3.x describe_cluster() pops an 'endpoint_type' field that
                # Redpanda's DescribeCluster response omits; rebuild from client metadata.
                cluster_metadata = await asyncio.to_thread(self._cluster_metadata_fallback)
            except Exception as e:
                error_msg = str(e)
                if "cannot schedule new futures after" in error_msg or "interpreter shutdown" in error_msg:
                    logger.debug("Skipping cluster info retrieval during shutdown")
                    return {"brokers": [], "controller": None, "topics": []}
                raise

            # Handle both dict and object return types for compatibility
            if isinstance(cluster_metadata, dict):
                brokers = cluster_metadata.get("brokers", [])
                controller = cluster_metadata.get("controller")
                topics = cluster_metadata.get("topics", {})
            else:
                # Legacy object format
                brokers = getattr(cluster_metadata, "brokers", [])
                controller = getattr(cluster_metadata, "controller", None)
                topics = getattr(cluster_metadata, "topics", {})

            return {
                "brokers": [
                    {
                        "id": broker.get("node_id", broker.get("broker_id", broker.get("id", 0)))
                        if isinstance(broker, dict)
                        else getattr(broker, "node_id", getattr(broker, "id", 0)),
                        "host": broker.get("host", "") if isinstance(broker, dict) else getattr(broker, "host", ""),
                        "port": broker.get("port", 0) if isinstance(broker, dict) else getattr(broker, "port", 0),
                    }
                    for broker in brokers
                ],
                "controller": controller.get("node_id", controller.get("id", None))
                if isinstance(controller, dict) and controller
                else (getattr(controller, "node_id", getattr(controller, "id", None)) if controller else None),
                "topics": list(topics.keys()) if hasattr(topics, "keys") else list(topics) if isinstance(topics, dict) else [],
            }

        except Exception as e:
            logger.error(f"Failed to get cluster info: {e}")
            msg = f"Cluster info retrieval failed: {e}"
            raise RedpandaClientError(msg) from e

    async def get_topic_info(self, topic: str) -> dict[str, Any]:
        """
        Get information about a specific topic.

        Args:
            topic: Topic name

        Returns:
            Dictionary with topic metadata
        """
        try:
            if not self._admin_client:
                await self._ensure_admin_client()

            if not self._admin_client:
                msg = "Admin client is not initialized"
                raise RPConnectionError(msg)

            try:
                topic_metadata = await asyncio.to_thread(self._admin_client.describe_topics, [topic])
            except Exception as e:
                error_msg = str(e)
                if "cannot schedule new futures after" in error_msg or "interpreter shutdown" in error_msg:
                    logger.debug("Skipping topic info retrieval during shutdown")
                    return {"name": topic, "partitions": 0, "replication_factor": 0, "partition_details": []}
                raise

            if not topic_metadata:
                msg = f"Topic {topic} not found"
                raise TopicError(msg)

            metadata = topic_metadata[0]

            # Handle both dict and object return types for compatibility
            if isinstance(metadata, dict):
                name = metadata.get("name", topic)
                partitions = metadata.get("partitions", [])
            else:
                # Legacy object format
                name = getattr(metadata, "name", topic)
                partitions = getattr(metadata, "partitions", [])

            return {
                "name": name,
                "partitions": len(partitions),
                "replication_factor": len(
                    partitions[0].get("replicas", [])
                    if isinstance(partitions[0], dict)
                    else getattr(partitions[0], "replicas", [])
                )
                if partitions
                else 0,
                "partition_details": [
                    {
                        "id": partition.get("id", 0) if isinstance(partition, dict) else getattr(partition, "id", 0),
                        "leader": partition.get("leader", -1)
                        if isinstance(partition, dict)
                        else getattr(partition, "leader", -1),
                        "replicas": partition.get("replicas", [])
                        if isinstance(partition, dict)
                        else getattr(partition, "replicas", []),
                        "isr": partition.get("isr", []) if isinstance(partition, dict) else getattr(partition, "isr", []),
                    }
                    for partition in partitions
                ],
            }

        except Exception as e:
            logger.error(f"Failed to get topic info for {topic}: {e}")
            msg = f"Topic info retrieval failed: {e}"
            raise TopicError(msg) from e


# Factory function for easy client creation
def create_redpanda_client(brokers: list[str] | None = None, client_id: str | None = None) -> RedpandaClient:
    """
    Create a new Redpanda client instance.

    Args:
        brokers: List of broker addresses (optional, uses env var if not provided)
        client_id: Client identifier (optional, auto-generated if not provided)

    Returns:
        Configured RedpandaClient instance
    """
    return RedpandaClient(brokers=brokers, client_id=client_id)
