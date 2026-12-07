"""Redpanda's schema registry on a real Redpanda: registration, validation on produce and on consume."""

import asyncio
import json
import uuid
from collections.abc import Callable

import httpx
import pytest
from kafka import KafkaConsumer, KafkaProducer
from pydantic import BaseModel

from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.utils.redpanda import (
    RedpandaClient,
    SchemaError,
    SchemaValidationError,
    kafka_auth_settings,
    message_payload,
)
from shared.utils.schema_registry import (
    SCHEMA_ID_HEADER,
    SchemaRegistry,
    SchemaRegistryError,
    basic_auth,
    subject_for,
    tls_verify,
)


class Ping(BaseModel):
    song_id: str
    count: int


class PingWithNote(Ping):
    note: str | None = None


class PingRetyped(BaseModel):
    song_id: str
    count: str  # int became str: not backward compatible


def subjects(registry_url: str) -> list[str]:
    listed: list[str] = httpx.get(f"{registry_url}/subjects", auth=basic_auth(), timeout=5, verify=tls_verify()).json()
    return listed


def client(brokers: str, registry_url: str) -> RedpandaClient:
    return RedpandaClient(brokers=[brokers], client_id=f"t-{uuid.uuid4().hex[:8]}", schema_registry_url=registry_url)


def command() -> str:
    return AudioProcessingCommand(song_id="s1", command=AudioProcessingCommandType.SPLIT).model_dump_json()


@pytest.mark.asyncio
async def test_registers_and_stamps_valid_messages(
    redpanda: str, schema_registry_url: str, new_topic: Callable[[str], str]
) -> None:
    topic = new_topic("audio-commands")
    rp = client(redpanda, schema_registry_url)
    ids = await rp.register_schemas({topic: AudioProcessingCommand})
    assert await rp.send_message(topic, command(), key="s1")
    await rp.subscribe([topic], group_id=f"g-{uuid.uuid4().hex[:8]}")
    got = []
    for _ in range(20):
        got = await rp.poll_messages(1000)
        if got:
            break
    await rp.disconnect()
    assert len(got) == 1
    assert got[0]["schema_id"] == ids[topic]
    payload = message_payload(got[0])
    assert payload is not None
    assert payload["song_id"] == "s1"
    stored = SchemaRegistry(schema_registry_url).schema_text(ids[topic])
    assert json.loads(stored)["title"] == "AudioProcessingCommand"
    found = await asyncio.to_thread(subjects, schema_registry_url)
    assert subject_for(topic) in found


@pytest.mark.asyncio
async def test_refuses_an_invalid_message_on_produce(
    redpanda: str, schema_registry_url: str, new_topic: Callable[[str], str]
) -> None:
    topic = new_topic("audio-commands")
    rp = client(redpanda, schema_registry_url)
    await rp.register_schemas({topic: AudioProcessingCommand})
    for bad in ['{"song_id": "s1", "command": "dance"}', "not json", '{"command": "split"}']:
        with pytest.raises(SchemaValidationError):
            await rp.send_message(topic, bad, key="s1")
    await rp.disconnect()
    consumer = KafkaConsumer(
        topic,
        bootstrap_servers=[redpanda],
        auto_offset_reset="earliest",
        consumer_timeout_ms=3000,
        **kafka_auth_settings(),
    )
    assert list(consumer) == []  # nothing reached the topic
    consumer.close()


@pytest.mark.asyncio
async def test_drops_an_invalid_record_on_consume(
    redpanda: str, schema_registry_url: str, new_topic: Callable[[str], str]
) -> None:
    topic = new_topic("audio-commands")
    # A producer that does not check (or is a version behind) puts a bad record between two good ones
    raw = KafkaProducer(
        bootstrap_servers=[redpanda], value_serializer=lambda v: json.dumps(v).encode(), **kafka_auth_settings()
    )
    for content in (command(), '{"song_id": "s2", "command": "dance"}', json.dumps({"x": 1}), command()):
        raw.send(topic, {"content": content, "timestamp": 0, "client_id": "raw"}).get(timeout=10)
    raw.send(topic, {"no": "envelope"}).get(timeout=10)
    raw.close()
    rp = client(redpanda, schema_registry_url)
    await rp.register_schemas({topic: AudioProcessingCommand})
    await rp.subscribe([topic], group_id=f"g-{uuid.uuid4().hex[:8]}")
    got = []
    for _ in range(20):
        got += await rp.poll_messages(1000)
        if len(got) >= 2:
            break
    await rp.disconnect()
    assert len(got) == 2
    assert all(m["schema_id"] is None for m in got)  # the raw producer did not stamp them


def test_registry_rules_schema_evolution(schema_registry_url: str, new_topic: Callable[[str], str]) -> None:
    topic = new_topic("pings")
    registry = SchemaRegistry(schema_registry_url)
    first = registry.register(topic, Ping)
    assert registry.register(topic, Ping) == first  # same schema, same id
    assert registry.register(topic, PingWithNote) != first  # an optional field is a compatible change
    with pytest.raises(SchemaRegistryError, match="409"):
        registry.register(topic, PingRetyped)


@pytest.mark.asyncio
async def test_connect_registers_the_shared_topics(redpanda: str, schema_registry_url: str) -> None:
    rp = client(redpanda, schema_registry_url)
    await rp.connect()
    await rp.disconnect()
    found = await asyncio.to_thread(subjects, schema_registry_url)
    assert {"audio-commands-value", "separated-events-value", "melody-events-value", "lyrics-events-value"} <= set(found)


@pytest.mark.asyncio
async def test_without_a_registry_nothing_is_checked(
    redpanda: str, new_topic: Callable[[str], str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SCHEMA_REGISTRY_URL", raising=False)
    topic = new_topic("audio-commands")
    rp = RedpandaClient(brokers=[redpanda])
    assert await rp.send_message(topic, "anything at all", key="k")
    with pytest.raises(SchemaError):
        await rp.register_schemas()
    await rp.disconnect()


def test_the_schema_id_header_name() -> None:
    assert SCHEMA_ID_HEADER == "schema-id"
