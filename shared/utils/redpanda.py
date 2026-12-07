"""
Redpanda client for event streaming in the karaoke system.

A thin async wrapper over kafka-python: every call runs in a thread, and any failure underneath comes back as one
of this module's errors (RedpandaClientError and its subclasses), with the cause attached.

Messages travel in an envelope (``Envelope``): ``send_message`` wraps the text it is given, and ``poll_messages``
returns each record as a ``Message`` whose ``value`` is the decoded JSON. Anything can arrive on a topic, so
``message_payload`` and ``command_from_message`` check the shape before handing it on.

With a schema registry (``schema_registry_url`` or SCHEMA_REGISTRY_URL), ``connect`` calls ``register_schemas``, which
registers the models of the topics (shared.utils.schema_registry.TOPIC_MODELS). From then on ``send_message`` refuses a
payload that is not valid for its topic's schema and stamps the record with the schema's id, and ``poll_messages`` drops
(and logs) records whose payload is not valid. Topics that are not registered work as before.
"""

import asyncio
import json
import os
import time
import uuid
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, ParamSpec, TypedDict, TypeVar

from kafka import KafkaAdminClient, KafkaConsumer, KafkaProducer, TopicPartition
from kafka.admin import NewTopic
from kafka.errors import KafkaConnectionError, TopicAlreadyExistsError
from pydantic import BaseModel, ValidationError

from shared.json_types import JSONObject, JSONValue
from shared.schemas.audio_command import AudioProcessingCommand
from shared.utils.logger import logger
from shared.utils.schema_registry import SCHEMA_ID_HEADER, TOPIC_MODELS, SchemaRegistry, SchemaRegistryError

if TYPE_CHECKING:
    from kafka.consumer.fetcher import ConsumerRecord
    from kafka.producer.future import FutureRecordMetadata

T = TypeVar("T")
P = ParamSpec("P")


class RedpandaClientError(Exception):
    """Base exception for Redpanda client errors."""


class RPConnectionError(RedpandaClientError):
    """Raised when connection to Redpanda fails."""


class MessageSendError(RedpandaClientError):
    """Raised when message sending fails."""


class TopicError(RedpandaClientError):
    """Raised when topic operations fail."""


class SchemaError(RedpandaClientError):
    """Raised when the schema registry cannot be used."""


class SchemaValidationError(MessageSendError):
    """Raised when a message is not valid for its topic's registered schema."""


class Envelope(TypedDict):
    """What ``send_message`` puts on the wire around the text it is given."""

    content: str
    timestamp: int
    client_id: str


class Message(TypedDict):
    """One record as ``poll_messages`` returns it. ``value`` is the decoded JSON (normally an ``Envelope``)."""

    topic: str
    partition: int
    offset: int
    key: str | None
    value: JSONValue
    timestamp: int
    schema_id: int | None  # the registry id the producer stamped on the record, if any


def message_with(value: JSONValue, *, topic: str = "test", key: str | None = None) -> Message:
    """A ``Message`` carrying ``value``, as ``poll_messages`` would return it (for tests and tools)."""
    return Message(topic=topic, partition=0, offset=0, key=key, value=value, timestamp=0, schema_id=None)


def message_text(message: Message) -> str | None:
    """The text a message's envelope carries, as ``send_message`` was given it; None when it is not an envelope."""
    value = message["value"]
    content = value.get("content") if isinstance(value, dict) else None
    return content if isinstance(content, str) else None


def message_payload(message: Message) -> JSONObject | None:
    """The JSON object a message's envelope carries (sent as a JSON string or as an object); None for anything else."""
    value = message["value"]
    if not isinstance(value, dict) or "content" not in value:
        return None
    content = value["content"]
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except ValueError:
            return None
    return content if isinstance(content, dict) else None


def message_content(value: JSONValue) -> JSONValue:
    """What an envelope carries (``value`` itself when it is not an envelope)."""
    return value.get("content") if isinstance(value, dict) and "content" in value else value


def _schema_id_of(headers: list[tuple[str, bytes]] | None) -> int | None:
    """The registry id a record's headers carry; None when there is none (or it is not a number)."""
    for name, raw in headers or []:
        if name == SCHEMA_ID_HEADER and raw.isdigit():
            return int(raw)
    return None


def command_from_message(message: Message) -> AudioProcessingCommand | None:
    """The audio processing command a message carries, or None when it does not carry a valid one."""
    payload = message_payload(message)
    if payload is None:
        logger.warning("Ignored a message on %s that is not a JSON envelope", message["topic"])
        return None
    try:
        command = AudioProcessingCommand.model_validate(payload)
    except ValidationError as err:
        logger.warning("Ignored an invalid command on %s: %d invalid fields", message["topic"], err.error_count())
        return None
    logger.debug("Parsed command: %s for song_id=%s", command.command, command.song_id)
    return command


def kafka_auth_settings() -> dict[str, str]:
    """
    The login and TLS settings every kafka-python client takes.

    The login is SCRAM, from REDPANDA_SASL_USER and REDPANDA_SASL_PASSWORD. No login set gives a connection without one
    (a broker without SASL, as in unit tests). A user without a password, or the reverse, is a mistake in .env and
    raises rather than connecting without a login. REDPANDA_TLS_CA, a PEM file holding the CA the broker's certificate
    was signed by, moves the connection onto TLS.
    """
    user = os.getenv("REDPANDA_SASL_USER")
    password = os.getenv("REDPANDA_SASL_PASSWORD")
    ca_file = os.getenv("REDPANDA_TLS_CA") or None
    if not user and not password:
        return {"security_protocol": "SSL", "ssl_cafile": ca_file} if ca_file else {}
    if not user or not password:
        msg = "Set both REDPANDA_SASL_USER and REDPANDA_SASL_PASSWORD, or neither"
        raise RedpandaClientError(msg)
    return scram_settings(user, password, ca_file=ca_file)


def scram_settings(user: str, password: str, ca_file: str | None = None) -> dict[str, str]:
    """kafka-python's settings for a SCRAM-SHA-256 login, over TLS trusting CA_FILE when given, else over plain TCP."""
    settings = {
        "security_protocol": "SASL_PLAINTEXT",
        "sasl_mechanism": "SCRAM-SHA-256",
        "sasl_plain_username": user,
        "sasl_plain_password": password,
    }
    if ca_file:
        settings |= {"security_protocol": "SASL_SSL", "ssl_cafile": ca_file}
    return settings


def _at_shutdown(err: BaseException) -> bool:
    """True for the error asyncio raises when a thread is started while the interpreter is exiting."""
    text = str(err)
    return isinstance(err, RuntimeError) and ("cannot schedule new futures after" in text or "interpreter shutdown" in text)


class RedpandaClient:
    """High-level async Redpanda client: produce, consume and manage topics."""

    def __init__(
        self,
        brokers: list[str] | None = None,
        client_id: str | None = None,
        group_id: str | None = None,
        auto_offset_reset: str = "earliest",
        session_timeout_ms: int = 30000,
        request_timeout_ms: int = 40000,
        *,
        enable_auto_commit: bool = True,
        schema_registry_url: str | None = None,
    ) -> None:
        """
        Initialize Redpanda client.

        Args:
            brokers: List of broker addresses (host:port); REDPANDA_BROKERS when not given
            client_id: Unique client identifier
            group_id: Consumer group ID
            auto_offset_reset: Where to start consuming ('earliest' or 'latest')
            session_timeout_ms: Consumer session timeout
            request_timeout_ms: Request timeout for operations
            enable_auto_commit: Whether to auto-commit offsets
            schema_registry_url: The schema registry's URL; SCHEMA_REGISTRY_URL when not given (none: no validation)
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

        registry_url = schema_registry_url or os.getenv("SCHEMA_REGISTRY_URL")
        self._registry = SchemaRegistry(registry_url) if registry_url else None
        self._schema_ids: dict[str, int] = {}  # topic -> registry id, for the topics registered
        self._models: dict[str, type[BaseModel]] = {}

        logger.info("Initialized Redpanda client %s with brokers: %s", self.client_id, self.brokers)

    def _get_default_brokers(self) -> list[str]:
        """Get default broker addresses from environment."""
        brokers_env: str = os.getenv("REDPANDA_BROKERS", "redpanda:9092")
        return [broker.strip() for broker in brokers_env.split(",")]

    async def _run(
        self,
        what: str,
        error: type[RedpandaClientError],
        on_shutdown: T,
        func: Callable[P, T],
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> T:
        """Run a kafka-python call in a thread; ``on_shutdown`` while the interpreter exits, else ``error`` on failure."""
        try:
            result = await asyncio.to_thread(func, *args, **kwargs)
        except RedpandaClientError:
            raise
        except Exception as err:  # the boundary: whatever kafka-python raises becomes this module's error
            if _at_shutdown(err):
                logger.debug("Skipping %s during shutdown", what)
                return on_shutdown
            logger.exception("%s failed (%s)", what, func)
            msg = f"{what} failed: {err}"
            raise error(msg) from err
        else:
            return result

    def _connection_settings(self) -> dict[str, Any]:
        """What the admin client, producer and consumer all need: where the brokers are, who we are, and the login."""
        return {
            "bootstrap_servers": self.brokers,
            "client_id": self.client_id,
            "request_timeout_ms": self.request_timeout_ms,
            **kafka_auth_settings(),
        }

    async def connect(self) -> None:
        """
        Establish connection to Redpanda cluster.

        Raises:
            RPConnectionError: If connection fails
        """
        logger.info("Connecting to Redpanda brokers: %s", self.brokers)
        try:
            self._admin_client = KafkaAdminClient(**self._connection_settings())
        except KafkaConnectionError as err:
            logger.exception("No Redpanda brokers available")
            msg = f"Cannot connect to Redpanda brokers: {self.brokers}"
            raise RPConnectionError(msg) from err
        except Exception as err:  # the boundary, as in _run
            logger.exception("Failed to connect to Redpanda")
            msg = f"Redpanda connection failed: {err}"
            raise RPConnectionError(msg) from err
        topics = await self._run("Redpanda connection", RPConnectionError, None, self._admin_client.list_topics)
        self._connected = True  # also at shutdown (topics is None): nothing more will be asked of it
        if topics is not None:
            logger.info("Successfully connected to Redpanda. Topics available: %s", len(topics))
        if self._registry is not None and not self._schema_ids and topics is not None:
            await self.register_schemas()

    async def _close(self, what: str, close: Callable[[], None]) -> None:
        try:
            await self._run(f"closing the {what}", RedpandaClientError, None, close)
        except RedpandaClientError:
            logger.warning("Error closing %s", what, exc_info=True)  # closing goes on with the next part

    async def disconnect(self) -> None:
        """Close all connections and clean up resources."""
        logger.info("Disconnecting from Redpanda")
        if self._producer:
            await self._close("producer", self._producer.close)
            self._producer = None
        if self._consumer:
            await self._close("consumer", self._consumer.close)
            self._consumer = None
        if self._admin_client:
            await self._close("admin client", self._admin_client.close)
            self._admin_client = None
        self._connected = False
        logger.info("Successfully disconnected from Redpanda")

    async def is_connected(self) -> bool:
        """Check if client is connected to Redpanda."""
        return self._connected

    async def _admin(self) -> KafkaAdminClient:
        """The admin client, connecting first when there is none yet."""
        if not self._admin_client:
            logger.warning("Admin client not available, attempting to connect...")
            await self.connect()
        if not self._admin_client:
            msg = "Admin client is not initialized"
            raise RPConnectionError(msg)
        return self._admin_client

    def _get_producer(self) -> KafkaProducer:
        """Get or create producer instance."""
        if not self._producer:
            self._producer = KafkaProducer(
                **self._connection_settings(),
                value_serializer=lambda v: json.dumps(v).encode("utf-8"),
                key_serializer=lambda k: k.encode("utf-8") if k else None,
                acks="all",
                retries=3,
            )
        return self._producer

    async def register_schemas(self, models: dict[str, type[BaseModel]] | None = None) -> dict[str, int]:
        """
        Register the schemas of ``models`` (topic -> model; the shared topics when not given) and start checking them.

        Returns:
            The registry id of each topic's schema

        Raises:
            SchemaError: If there is no registry configured, or it cannot be reached or refuses a schema
        """
        if self._registry is None:
            msg = "No schema registry: set SCHEMA_REGISTRY_URL or pass schema_registry_url"
            raise SchemaError(msg)
        registry = self._registry
        for topic, model in (TOPIC_MODELS if models is None else models).items():
            try:
                schema_id = await asyncio.to_thread(registry.register, topic, model)
            except SchemaRegistryError as err:
                raise SchemaError(str(err)) from err
            self._schema_ids[topic] = schema_id
            self._models[topic] = model
            logger.info("Registered the schema of %s as %s (id %s)", topic, model.__name__, schema_id)
        return dict(self._schema_ids)

    def _check_payload(self, topic: str, content: object) -> str | None:
        """Why ``content`` is not valid for ``topic``'s schema; None when it is (or the topic has no schema)."""
        model = self._models.get(topic)
        if model is None:
            return None
        try:
            payload = json.loads(content) if isinstance(content, str) else content
            model.model_validate(payload)
        except (ValueError, ValidationError) as err:
            return str(err)
        return None

    async def send_message(self, topic: str, message: str, key: str, partition: int | None = None) -> bool:
        """
        Send one message (in an ``Envelope``) and wait for the broker to confirm it.

        Returns:
            True once sent; False when skipped because the interpreter is exiting

        Raises:
            MessageSendError: If sending fails
        """
        if (problem := self._check_payload(topic, message)) is not None:
            msg = f"The message for {topic} does not match its schema: {problem}"
            raise SchemaValidationError(msg)
        envelope = Envelope(content=message, timestamp=int(time.time() * 1000), client_id=self.client_id)
        what = f"Sending a message to {topic}"
        future = await self._run(what, MessageSendError, None, self._producer_send, topic, envelope, key, partition)
        if future is None:
            return False
        record_metadata = await self._run(what, MessageSendError, None, future.get, timeout=10)
        if record_metadata is None:
            return False
        logger.debug("Message sent to %s partition %s offset %s", topic, record_metadata.partition, record_metadata.offset)
        return True

    def _producer_send(
        self, topic: str, value: JSONObject | Envelope, key: str | None, partition: int | None = None
    ) -> "FutureRecordMetadata":
        schema_id = self._schema_ids.get(topic)
        headers = None if schema_id is None else [(SCHEMA_ID_HEADER, str(schema_id).encode())]
        return self._get_producer().send(topic, value=value, key=key, partition=partition, headers=headers)

    def _get_consumer(self, topics: list[str], group_id: str | None = None) -> KafkaConsumer:
        """Get or create consumer instance."""
        if not self._consumer:
            # For consumer groups, don't pass topics to constructor - use subscribe() instead
            consumer_topics = [] if (group_id or self.group_id) else topics
            self._consumer = KafkaConsumer(
                *consumer_topics,
                **self._connection_settings(),
                group_id=group_id or self.group_id,
                auto_offset_reset=self.auto_offset_reset,
                enable_auto_commit=self.enable_auto_commit,
                session_timeout_ms=self.session_timeout_ms,
                value_deserializer=lambda v: json.loads(v.decode("utf-8")),
                key_deserializer=lambda k: k.decode("utf-8") if k else None,
            )
        return self._consumer

    async def subscribe(self, topics: list[str], group_id: str | None = None) -> None:
        """Subscribe to topics for consumption (``group_id`` overrides the client's consumer group)."""
        consumer = self._get_consumer(topics, group_id)
        await self._run(f"Subscribing to {topics}", RedpandaClientError, None, consumer.subscribe, topics)
        logger.info("Subscribed to topics: %s with group: %s", topics, group_id or self.group_id)

    async def poll_messages(self, timeout_ms: int = 1000) -> list[Message]:
        """The messages that arrived on the subscribed topics, waiting up to ``timeout_ms`` for some."""
        if not self._consumer:
            return []
        batch: dict[TopicPartition, list[ConsumerRecord]] = await self._run(
            "Polling messages", RedpandaClientError, {}, self._consumer.poll, timeout_ms=timeout_ms
        )
        messages: list[Message] = []
        for records in batch.values():
            for record in records:
                if (problem := self._check_payload(record.topic, message_content(record.value))) is not None:
                    logger.warning(
                        "Dropped a record at %s[%s]@%s: invalid for its schema: %s",
                        record.topic,
                        record.partition,
                        record.offset,
                        problem,
                    )
                    continue
                messages.append(
                    Message(
                        topic=record.topic,
                        partition=record.partition,
                        offset=record.offset,
                        key=record.key,
                        value=record.value,
                        timestamp=record.timestamp,
                        schema_id=_schema_id_of(record.headers),
                    )
                )
        logger.debug("Polled %s messages", len(messages))
        return messages

    async def commit_offsets(self) -> None:
        """Commit current consumer offsets."""
        if self._consumer:
            await self._run("Committing offsets", RedpandaClientError, None, self._consumer.commit)
            logger.debug("Consumer offsets committed")

    async def create_topic(self, topic: str, partitions: int = 1, replication_factor: int = 1) -> bool:
        """Create a topic (one that already exists counts as created). False when skipped at shutdown."""
        admin = await self._wrap_admin("Topic creation")
        new_topic = NewTopic(name=topic, num_partitions=partitions, replication_factor=replication_factor)

        def create() -> bool:
            try:
                admin.create_topics([new_topic])
            except TopicAlreadyExistsError:
                logger.warning("Topic %s already exists", topic)
            return True

        created = await self._run("Topic creation", TopicError, None, create)
        if created is None:  # skipped at shutdown
            return False
        logger.info("Created topic: %s with %s partitions", topic, partitions)
        return True

    async def _wrap_admin(self, what: str) -> KafkaAdminClient:
        """``_admin``, with a connection failure reported as a TopicError for ``what``."""
        try:
            return await self._admin()
        except RPConnectionError as err:
            msg = f"{what} failed: {err}"
            raise TopicError(msg) from err

    async def delete_topic(self, topic: str) -> bool:
        """Delete a topic. False when skipped at shutdown."""
        admin = await self._wrap_admin("Topic deletion")

        def delete() -> bool:
            admin.delete_topics([topic])
            return True

        deleted = await self._run("Topic deletion", TopicError, None, delete)
        if deleted is None:  # skipped at shutdown
            return False
        logger.info("Deleted topic: %s", topic)
        return True

    async def list_topics(self) -> list[str]:
        """The names of all topics (empty at shutdown)."""
        admin = await self._wrap_admin("Topic listing")
        no_topics: list[str] = []
        topics = await self._run("Topic listing", TopicError, no_topics, admin.list_topics)
        return list(topics)

    async def topic_exists(self, topic: str) -> bool:
        """Whether a topic exists (False when the broker cannot be asked)."""
        try:
            topics = await self.list_topics()
        except RedpandaClientError:
            return False
        return topic in topics


def create_redpanda_client(brokers: list[str] | None = None, client_id: str | None = None) -> RedpandaClient:
    """A client for ``brokers`` (REDPANDA_BROKERS when not given) with ``client_id`` (generated when not given)."""
    return RedpandaClient(brokers=brokers, client_id=client_id)
