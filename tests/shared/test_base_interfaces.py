"""Characterisation: the abstract interfaces of shared/interfaces (endpoints, producer, consumer).

They are contracts, not behaviour, so the tests pin what a service gets from them: the common endpoints of
BaseEndpoints, that the abstract methods must be overridden, and that each abstract method has an empty default.
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from shared.interfaces.base_consumer import BaseConsumer
from shared.interfaces.base_endpoints import BaseEndpoints
from shared.interfaces.base_producer import BaseProducer
from shared.utils.redpanda import Message


class Ping(BaseModel):  # type: ignore[explicit-any]  # pydantic's metaclass is typed with Any
    song_id: str


class MinimalEndpoints(BaseEndpoints):
    """The least a service has to write: both abstract methods, here serving the base endpoints by hand."""

    def register_endpoints(self, app: FastAPI) -> None:
        app.add_api_route("/ready", self.ready_endpoint)
        self.register_additional_endpoints(app)

    def register_additional_endpoints(self, app: FastAPI) -> None:
        app.add_api_route("/extra", lambda: {"extra": True})


class SuperEndpoints(BaseEndpoints):
    """Calls the abstract methods' own bodies, which do nothing."""

    def register_endpoints(self, app: FastAPI) -> None:
        BaseEndpoints.register_endpoints(self, app)

    def register_additional_endpoints(self, app: FastAPI) -> None:
        BaseEndpoints.register_additional_endpoints(self, app)


def test_base_endpoints_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError, match="abstract"):
        BaseEndpoints()  # type: ignore[abstract]


def test_the_service_name_defaults_to_service() -> None:
    assert MinimalEndpoints().service_name == "service"
    assert MinimalEndpoints("notes").service_name == "notes"


def test_health_and_status_say_ok_with_the_service_name() -> None:
    endpoints = MinimalEndpoints("notes")
    assert endpoints.health_endpoint() == {"status": "ok", "service": "notes"}
    assert endpoints.status_endpoint() == {"status": "ok", "service": "notes"}


def test_ready_says_ready_with_the_service_name() -> None:
    assert MinimalEndpoints("notes").ready_endpoint() == {"ready": True, "service": "notes"}


def test_metrics_are_one_prometheus_gauge_named_after_the_service() -> None:
    assert MinimalEndpoints("notes").metrics_endpoint() == (
        "# HELP notes_up Service up status\n# TYPE notes_up gauge\nnotes_up 1\n"
    )


def test_a_subclass_registers_its_own_routes() -> None:
    app = FastAPI()
    MinimalEndpoints("notes").register_endpoints(app)
    client = TestClient(app)
    assert client.get("/ready").json() == {"ready": True, "service": "notes"}
    assert client.get("/extra").json() == {"extra": True}


def test_the_abstract_register_methods_do_nothing() -> None:
    app = FastAPI()
    endpoints = SuperEndpoints()
    endpoints.register_endpoints(app)
    endpoints.register_additional_endpoints(app)
    assert not [route for route in app.routes if getattr(route, "path", "").startswith("/h")]


class EmptyProducer(BaseProducer[Ping]):
    """Every abstract method answers with the interface's own (empty) body."""

    async def send(self, topic: str | None = None, event: Ping | None = None, key: str | None = None) -> bool:
        return await BaseProducer.send(self, topic, event, key) is None

    async def connect(self) -> None:
        await BaseProducer.connect(self)

    async def disconnect(self) -> None:
        await BaseProducer.disconnect(self)

    async def create_topic(self, topic: str, partitions: int = 1, replication_factor: int = 1) -> bool:
        return await BaseProducer.create_topic(self, topic, partitions, replication_factor) is None

    async def delete_topic(self, topic: str) -> bool:
        return await BaseProducer.delete_topic(self, topic) is None

    async def topic_exists(self, topic: str) -> bool:
        return await BaseProducer.topic_exists(self, topic) is None


class EmptyConsumer(BaseConsumer):
    async def connect(self) -> None:
        await BaseConsumer.connect(self)

    async def disconnect(self) -> None:
        await BaseConsumer.disconnect(self)

    async def subscribe(self, topics: list[str], group_id: str | None = None) -> None:
        await BaseConsumer.subscribe(self, topics, group_id)

    async def poll_messages(self, timeout_ms: int = 1000) -> list[Message]:
        await BaseConsumer.poll_messages(self, timeout_ms)
        return []

    async def commit_offsets(self) -> None:
        await BaseConsumer.commit_offsets(self)


def test_the_producer_and_consumer_interfaces_are_abstract() -> None:
    with pytest.raises(TypeError, match="abstract"):
        BaseProducer()  # type: ignore[abstract]
    with pytest.raises(TypeError, match="abstract"):
        BaseConsumer()  # type: ignore[abstract]


@pytest.mark.asyncio
async def test_the_abstract_producer_methods_return_nothing() -> None:
    producer = EmptyProducer()
    await producer.connect()
    assert await producer.send("topic", Ping(song_id="a"), "key") is True
    assert await producer.create_topic("topic") is True
    assert await producer.delete_topic("topic") is True
    assert await producer.topic_exists("topic") is True
    await producer.disconnect()


@pytest.mark.asyncio
async def test_the_abstract_consumer_methods_return_nothing() -> None:
    consumer = EmptyConsumer()
    await consumer.connect()
    await consumer.subscribe(["topic"], "group")
    assert await consumer.poll_messages(5) == []
    await consumer.commit_offsets()
    await consumer.disconnect()
