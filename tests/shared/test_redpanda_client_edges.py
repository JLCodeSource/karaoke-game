# ruff: noqa: SLF001 - these tests pin the private helpers and state of the module they characterise
"""Characterisation: the Redpanda client's helpers, and the edges the happy path never reaches.

The helpers are pure. The failures come from the real Redpanda of shared/testing/servers.py where it can produce them (no
broker, a registry that refuses) and from stand-ins for kafka-python's objects where only the interpreter shutting
down can (a thread cannot be started then, which asyncio reports as a RuntimeError).
"""

import asyncio
import json
import uuid
from collections.abc import Callable
from typing import TYPE_CHECKING, cast

import pytest
from kafka.errors import KafkaConnectionError
from pydantic import BaseModel

from shared.json_types import JSONObject, JSONValue
from shared.testing.servers import free_port
from shared.utils import redpanda
from shared.utils.redpanda import (
    Message,
    MessageSendError,
    RedpandaClient,
    RedpandaClientError,
    RPConnectionError,
    SchemaError,
    TopicError,
    _schema_id_of,
    command_from_message,
    message_content,
    message_payload,
    message_text,
    message_with,
)
from shared.utils.schema_registry import SCHEMA_ID_HEADER

if TYPE_CHECKING:
    from kafka import KafkaAdminClient, KafkaConsumer, KafkaProducer


def shutdown_error() -> RuntimeError:
    return RuntimeError("cannot schedule new futures after interpreter shutdown")


def shutting_down(*_args: object, **_kwargs: object) -> None:
    raise shutdown_error()


def failing(*_args: object, **_kwargs: object) -> None:
    msg = "the broker said no"
    raise ValueError(msg)


class Stub:
    """Stands in for a kafka-python object: every method it is asked for is ``behaviour``."""

    def __init__(self, behaviour: object = shutting_down, **methods: object) -> None:
        self._behaviour = behaviour
        self._methods = methods

    def __getattr__(self, name: str) -> object:
        return self._methods.get(name, self._behaviour)


class Ping(BaseModel):  # type: ignore[explicit-any]  # pydantic's metaclass is typed with Any
    song_id: str


def client_with(
    *,
    admin: Stub | None = None,
    producer: Stub | None = None,
    consumer: Stub | None = None,
    registry_url: str | None = None,
) -> RedpandaClient:
    client = RedpandaClient(brokers=["127.0.0.1:1"], client_id="edge", schema_registry_url=registry_url)
    client._admin_client = cast("KafkaAdminClient", admin)
    client._producer = cast("KafkaProducer", producer)
    client._consumer = cast("KafkaConsumer", consumer)
    return client


# the helpers -------------------------------------------------------------------------------------------------------


def envelope(content: JSONValue) -> Message:
    return message_with({"content": content, "timestamp": 1, "client_id": "c"})


def test_message_with_builds_a_message_as_poll_messages_returns_it() -> None:
    message = message_with({"a": 1}, topic="t", key="k")
    assert message == {
        "topic": "t",
        "partition": 0,
        "offset": 0,
        "key": "k",
        "value": {"a": 1},
        "timestamp": 0,
        "schema_id": None,
    }
    assert message_with(1)["topic"] == "test"


def test_message_text_is_the_envelopes_string_or_none() -> None:
    assert message_text(envelope("hello")) == "hello"
    assert message_text(envelope({"a": 1})) is None
    assert message_text(message_with("plain")) is None
    assert message_text(message_with({"other": "x"})) is None


def test_message_payload_reads_a_json_string_or_an_object() -> None:
    assert message_payload(envelope('{"a": 1}')) == {"a": 1}
    assert message_payload(envelope({"a": 1})) == {"a": 1}


@pytest.mark.parametrize(
    "message",
    [message_with("plain"), message_with([1]), message_with({"other": 1}), envelope("not json"), envelope("[1]"), envelope(5)],
)
def test_message_payload_is_none_for_anything_else(message: Message) -> None:
    assert message_payload(message) is None


def test_message_content_is_the_envelopes_content_or_the_value_itself() -> None:
    assert message_content({"content": "x", "timestamp": 1}) == "x"
    assert message_content({"a": 1}) == {"a": 1}
    assert message_content("plain") == "plain"


def test_schema_id_of_reads_the_numeric_header() -> None:
    assert _schema_id_of([("other", b"1"), (SCHEMA_ID_HEADER, b"42")]) == 42
    assert _schema_id_of([(SCHEMA_ID_HEADER, b"abc")]) is None
    assert _schema_id_of([("other", b"1")]) is None
    assert _schema_id_of([]) is None
    assert _schema_id_of(None) is None


def test_command_from_message_accepts_a_valid_command() -> None:
    command = command_from_message(envelope(json.dumps({"song_id": "s1", "command": "split"})))
    assert command is not None
    assert (command.song_id, command.command.value) == ("s1", "split")


def test_command_from_message_ignores_what_is_not_an_envelope_or_not_valid() -> None:
    assert command_from_message(message_with("plain")) is None
    assert command_from_message(envelope(json.dumps({"song_id": "s1", "command": "dance"}))) is None


def test_the_shutdown_error_is_recognised_by_its_text_only() -> None:
    assert redpanda._at_shutdown(shutdown_error())
    assert redpanda._at_shutdown(RuntimeError("interpreter shutdown"))
    assert not redpanda._at_shutdown(RuntimeError("something else"))
    assert not redpanda._at_shutdown(ValueError("cannot schedule new futures after"))


def test_create_redpanda_client_uses_the_given_brokers_and_id() -> None:
    client = redpanda.create_redpanda_client(brokers=["b:1"], client_id="me")
    assert (client.brokers, client.client_id) == (["b:1"], "me")


def test_brokers_default_to_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDPANDA_BROKERS", "a:1, b:2")
    assert RedpandaClient().brokers == ["a:1", "b:2"]
    monkeypatch.delenv("REDPANDA_BROKERS")
    assert RedpandaClient().brokers == ["redpanda:9092"]


# _run ------------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_lets_this_modules_errors_through() -> None:
    def refuse() -> None:
        msg = "own"
        raise TopicError(msg)

    with pytest.raises(TopicError, match="own"):
        await RedpandaClient(brokers=["x:1"])._run("doing", MessageSendError, None, refuse)


@pytest.mark.asyncio
async def test_run_turns_any_other_failure_into_the_given_error_with_its_cause() -> None:
    with pytest.raises(MessageSendError, match="doing failed: the broker said no") as caught:
        await RedpandaClient(brokers=["x:1"])._run("doing", MessageSendError, None, failing)
    assert isinstance(caught.value.__cause__, ValueError)


@pytest.mark.asyncio
async def test_run_answers_with_the_fallback_while_the_interpreter_exits() -> None:
    assert await RedpandaClient(brokers=["x:1"])._run("doing", MessageSendError, "fallback", shutting_down) == "fallback"


# connecting ------------------------------------------------------------------------------------------------------


def refuse_connection(**_kwargs: object) -> None:
    msg = "no brokers"
    raise KafkaConnectionError(msg)


@pytest.fixture
def no_broker(monkeypatch: pytest.MonkeyPatch) -> RedpandaClient:
    """A client whose admin client cannot connect (kafka-python's own error for it)."""
    monkeypatch.setattr(redpanda, "KafkaAdminClient", refuse_connection)
    return RedpandaClient(brokers=["127.0.0.1:1"])


@pytest.mark.asyncio
async def test_connect_to_no_broker_is_a_connection_error(no_broker: RedpandaClient) -> None:
    with pytest.raises(RPConnectionError, match=r"Cannot connect to Redpanda brokers: \['127.0.0.1:1'\]"):
        await no_broker.connect()
    assert await no_broker.is_connected() is False


@pytest.mark.asyncio
async def test_connect_reports_any_other_failure_to_build_the_admin_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(redpanda, "KafkaAdminClient", failing)
    with pytest.raises(RPConnectionError, match="Redpanda connection failed: the broker said no"):
        await RedpandaClient(brokers=["x:1"]).connect()


@pytest.mark.asyncio
async def test_connect_at_shutdown_counts_as_connected_without_registering(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(redpanda, "KafkaAdminClient", lambda **_kw: Stub())
    client = RedpandaClient(brokers=["x:1"], schema_registry_url="http://127.0.0.1:1")
    await client.connect()
    assert await client.is_connected() is True
    assert client._schema_ids == {}


@pytest.mark.asyncio
async def test_connect_does_not_register_again_when_it_already_has_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(redpanda, "KafkaAdminClient", lambda **_kw: Stub(list_topics=lambda: ["a"]))
    client = RedpandaClient(brokers=["x:1"], schema_registry_url="http://127.0.0.1:1")
    client._schema_ids = {"t": 1}
    await client.connect()
    assert client._schema_ids == {"t": 1}


@pytest.mark.asyncio
async def test_disconnect_closes_everything_even_when_one_close_fails() -> None:
    closed: list[str] = []
    client = client_with(
        producer=Stub(close=failing),
        consumer=Stub(close=lambda: closed.append("consumer")),
        admin=Stub(close=lambda: closed.append("admin")),
    )
    client._connected = True
    await client.disconnect()
    assert closed == ["consumer", "admin"]
    assert (client._producer, client._consumer, client._admin_client) == (None, None, None)
    assert await client.is_connected() is False


@pytest.mark.asyncio
async def test_disconnect_with_nothing_open_is_fine() -> None:
    await RedpandaClient(brokers=["x:1"]).disconnect()


@pytest.mark.asyncio
async def test_a_client_without_an_admin_connects_first_and_keeps_the_connection(redpanda: str) -> None:
    client = RedpandaClient(brokers=[redpanda])
    try:
        assert isinstance(await client.list_topics(), list)
        assert await client.is_connected() is True
    finally:
        await client.disconnect()


@pytest.mark.asyncio
async def test_a_connect_that_leaves_no_admin_client_is_a_connection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    client = RedpandaClient(brokers=["x:1"])

    async def connect_without_admin() -> None:
        return None

    monkeypatch.setattr(client, "connect", connect_without_admin)
    with pytest.raises(RPConnectionError, match="Admin client is not initialized"):
        await client._admin()


# schemas ---------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_register_schemas_needs_a_registry() -> None:
    with pytest.raises(SchemaError, match="No schema registry"):
        await RedpandaClient(brokers=["x:1"], schema_registry_url=None).register_schemas()


@pytest.mark.asyncio
async def test_register_schemas_reports_a_registry_that_cannot_be_reached(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SCHEMA_REGISTRY_URL", raising=False)
    client = RedpandaClient(brokers=["x:1"], schema_registry_url=f"http://127.0.0.1:{free_port()}")
    with pytest.raises(SchemaError, match="failed"):
        await client.register_schemas({"pings": Ping})
    assert client._schema_ids == {}


@pytest.mark.asyncio
async def test_registry_url_defaults_to_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCHEMA_REGISTRY_URL", "http://registry:8081")
    registry = RedpandaClient(brokers=["x:1"])._registry
    assert registry is not None
    assert registry.url == "http://registry:8081"


def test_check_payload_accepts_text_or_an_object_and_ignores_unregistered_topics() -> None:
    client = RedpandaClient(brokers=["x:1"])
    client._models["pings"] = Ping
    assert client._check_payload("pings", '{"song_id": "a"}') is None
    assert client._check_payload("pings", {"song_id": "a"}) is None
    assert client._check_payload("other", "not even json") is None
    assert client._check_payload("pings", "not json") is not None
    assert client._check_payload("pings", {"song_id": 1}) is not None


# sending ---------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_send_message_skips_when_the_thread_cannot_start() -> None:
    client = client_with(producer=Stub(send=shutting_down))
    assert await client.send_message("t", "m", "k") is False


@pytest.mark.asyncio
async def test_send_message_skips_when_confirming_hits_shutdown() -> None:
    client = client_with(producer=Stub(send=lambda *_a, **_k: Stub()))
    assert await client.send_message("t", "m", "k") is False


@pytest.mark.asyncio
async def test_send_message_reports_a_failed_confirmation() -> None:
    client = client_with(producer=Stub(send=lambda *_a, **_k: Stub(get=failing)))
    with pytest.raises(MessageSendError, match="Sending a message to t failed"):
        await client.send_message("t", "m", "k")


@pytest.mark.asyncio
async def test_send_batch_skips_when_the_thread_cannot_start() -> None:
    client = client_with(producer=Stub(send=shutting_down))
    assert await client.send_messages_batch("t", [{"a": 1}]) is False


@pytest.mark.asyncio
async def test_send_batch_skips_when_confirming_hits_shutdown() -> None:
    client = client_with(producer=Stub(send=lambda *_a, **_k: Stub()))
    assert await client.send_messages_batch("t", [{"a": 1}]) is False


@pytest.mark.asyncio
async def test_send_batch_adds_a_timestamp_and_client_id_and_keys_by_the_field() -> None:
    sent: list[tuple[JSONObject, str | None]] = []

    def send(_topic: str, value: JSONObject, key: str | None, **_kw: object) -> Stub:
        sent.append((value, key))
        return Stub(get=lambda **_k: object())

    client = client_with(producer=Stub(send=send))
    assert await client.send_messages_batch("t", [{"id": 5, "a": 1}, {"a": 2}], key_field="id") is True
    assert [key for _, key in sent] == ["5", None]
    assert sent[0][0]["client_id"] == "edge"
    assert isinstance(sent[0][0]["timestamp"], int)


# consuming ---------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_polling_and_committing_without_a_consumer_do_nothing() -> None:
    client = RedpandaClient(brokers=["x:1"])
    assert await client.poll_messages(1) == []
    await client.commit_offsets()


@pytest.mark.asyncio
async def test_poll_at_shutdown_returns_nothing() -> None:
    assert await client_with(consumer=Stub(poll=shutting_down)).poll_messages(1) == []


@pytest.mark.asyncio
async def test_a_second_subscription_reuses_the_consumer(redpanda: str, new_topic: Callable[[str], str]) -> None:
    topic = new_topic("pings")
    client = RedpandaClient(brokers=[redpanda], group_id=f"g-{uuid.uuid4().hex[:8]}")
    try:
        await client.subscribe([topic])
        first = client._consumer
        await client.subscribe([topic], group_id="ignored-by-the-existing-consumer")
        assert client._consumer is first
    finally:
        await client.disconnect()


@pytest.mark.asyncio
async def test_a_failed_subscription_is_a_client_error() -> None:
    client = client_with(consumer=Stub(subscribe=failing))
    with pytest.raises(RedpandaClientError, match="Subscribing to"):
        await client.subscribe(["t"])


@pytest.mark.asyncio
async def test_commit_at_shutdown_is_skipped() -> None:
    await client_with(consumer=Stub(commit=shutting_down)).commit_offsets()


# topics ----------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_topic_calls_without_a_reachable_broker_are_topic_errors(no_broker: RedpandaClient) -> None:
    client = no_broker
    with pytest.raises(TopicError, match="Topic creation failed"):
        await client.create_topic("t")
    with pytest.raises(TopicError, match="Topic deletion failed"):
        await client.delete_topic("t")
    with pytest.raises(TopicError, match="Topic listing failed"):
        await client.list_topics()
    with pytest.raises(TopicError, match="Topic info retrieval failed"):
        await client.get_topic_info("t")
    assert await client.topic_exists("t") is False


@pytest.mark.asyncio
async def test_cluster_info_without_a_reachable_broker_is_a_client_error(no_broker: RedpandaClient) -> None:
    with pytest.raises(RedpandaClientError, match="Cluster info retrieval failed"):
        await no_broker.get_cluster_info()


@pytest.mark.asyncio
async def test_topic_calls_at_shutdown_are_skipped_with_empty_answers() -> None:
    client = client_with(admin=Stub())
    assert await client.create_topic("t") is False
    assert await client.delete_topic("t") is False
    assert await client.list_topics() == []
    assert await client.topic_exists("t") is False
    assert await client.get_cluster_info() == {"brokers": [], "controller": None, "topics": []}
    assert await client.get_topic_info("t") == {"name": "t", "partitions": 0, "replication_factor": 0, "partition_details": []}


@pytest.mark.asyncio
async def test_topic_info_of_an_unknown_topic_is_not_found() -> None:
    client = client_with(admin=Stub(describe_topics=lambda _topics: []))
    with pytest.raises(TopicError, match="Topic t not found"):
        await client.get_topic_info("t")


@pytest.mark.asyncio
async def test_topic_info_without_partitions_has_no_replication_factor() -> None:
    client = client_with(admin=Stub(describe_topics=lambda _topics: [{"name": "t", "partitions": []}]))
    assert await client.get_topic_info("t") == {"name": "t", "partitions": 0, "replication_factor": 0, "partition_details": []}


@pytest.mark.asyncio
async def test_topic_info_reads_either_spelling_of_a_partition() -> None:
    described = [{"name": "t", "partitions": [{"id": 3, "leader": 1, "replicas": [1, 2], "isr": [1]}]}]
    info = await client_with(admin=Stub(describe_topics=lambda _topics: described)).get_topic_info("t")
    assert info["replication_factor"] == 2
    assert info["partition_details"] == [{"id": 3, "leader": 1, "replicas": [1, 2], "isr": [1]}]


@pytest.mark.asyncio
async def test_cluster_info_reads_the_spellings_of_brokers_controller_and_topics() -> None:
    described = {
        "brokers": [{"broker_id": 4, "host": "h", "port": 9}, {"id": 5}],
        "controller": {"id": 4},
        "topics": {"a": {}, "b": {}},
    }
    info = await client_with(admin=Stub(describe_cluster=lambda: described)).get_cluster_info()
    assert info == {
        "brokers": [{"id": 4, "host": "h", "port": 9}, {"id": 5, "host": "", "port": 0}],
        "controller": 4,
        "topics": ["a", "b"],
    }


@pytest.mark.asyncio
async def test_cluster_info_without_a_controller_names_none() -> None:
    info = await client_with(admin=Stub(describe_cluster=lambda: {"brokers": [], "topics": ["a"]})).get_cluster_info()
    assert dict(info) == {"brokers": [], "controller": None, "topics": ["a"]}


@pytest.mark.asyncio
async def test_cluster_info_falls_back_to_the_clients_own_view_when_describe_cluster_breaks() -> None:
    broker = type("Broker", (), {"node_id": 1, "host": "h", "port": 2})()
    controller = type("Controller", (), {"node_id": 1})()
    cluster = type("Cluster", (), {"controller": controller, "brokers": lambda _self: [broker]})()

    def broken() -> None:
        msg = "endpoint_type"
        raise KeyError(msg)

    admin = Stub(describe_cluster=broken, list_topics=lambda: ["a"], _manager=type("Manager", (), {"cluster": cluster})())
    info = await client_with(admin=admin).get_cluster_info()
    assert info == {"brokers": [{"id": 1, "host": "h", "port": 2}], "controller": 1, "topics": ["a"]}


@pytest.mark.asyncio
async def test_creating_a_topic_that_already_exists_still_counts(redpanda: str, new_topic: Callable[[str], str]) -> None:
    topic = new_topic("pings")
    client = RedpandaClient(brokers=[redpanda])
    try:
        assert await client.create_topic(topic) is True
        assert await client.topic_exists(topic) is True
        assert (await client.get_topic_info(topic))["partitions"] == 1
    finally:
        await client.disconnect()


@pytest.mark.asyncio
async def test_a_message_sent_with_a_schema_is_stamped_and_read_back(
    redpanda: str, schema_registry_url: str, new_topic: Callable[[str], str]
) -> None:
    topic = new_topic("pings")
    client = RedpandaClient(brokers=[redpanda], schema_registry_url=schema_registry_url, group_id=f"g-{uuid.uuid4().hex[:8]}")
    try:
        await client.connect()
        ids = await client.register_schemas({topic: Ping})
        assert await client.send_message(topic, '{"song_id": "a"}', key="a", partition=0)
        await client.subscribe([topic])
        got: list[Message] = []
        for _ in range(20):
            got = await client.poll_messages(1000)
            if got:
                break
        assert [(m["key"], m["schema_id"]) for m in got] == [("a", ids[topic])]
        await client.commit_offsets()
    finally:
        await client.disconnect()
    await asyncio.sleep(0)
