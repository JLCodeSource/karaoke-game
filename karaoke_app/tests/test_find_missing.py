"""The find-missing job (real Postgres, a fake clock and fake lookups): batches, back-off, retry, cancel and resume."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text

from db import make_engine, make_sessions
from find_missing import BATCH_OVER, MAX_ATTEMPTS, Lookup, Runner
from find_missing_store import ItemRow, Progress, RunInProgressError, RunRow, RunStore
from lookups import LookupFailedError

START = datetime(2030, 1, 1, tzinfo=UTC)


@pytest_asyncio.fixture
async def store(database_url: str) -> AsyncIterator[RunStore]:
    engine = make_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE find_missing_runs CASCADE"))
    yield RunStore(make_sessions(engine))
    await engine.dispose()


class Clock:
    def __init__(self) -> None:
        self.now = START
        self.slept: list[float] = []

    def __call__(self) -> datetime:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += timedelta(seconds=seconds)


class Services:
    """Fake lookups: each target id says what happens to it, one answer per try (the last one repeats)."""

    def __init__(self, clock: Clock, **answers: list[bool | Exception]) -> None:
        self.clock, self.answers = clock, answers
        self.asked: list[tuple[str, datetime]] = []

    async def __call__(self, lookup: Lookup) -> bool:
        self.asked.append((lookup.target_id, self.clock.now))
        answers = self.answers.get(lookup.target_id, [True])
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


def lyrics(*ids: str) -> list[Lookup]:
    return [Lookup("file", i, "lyrics") for i in ids]


def runner(store: RunStore, clock: Clock, services: Services, batch_size: int = 50) -> Runner:
    return Runner(store, services, batch_size=batch_size, pause=60.0, clock=clock, sleep=clock.sleep)


async def progress(store: RunStore) -> Progress:
    latest = await store.latest()
    assert latest is not None
    return latest


@pytest.mark.asyncio
async def test_a_run_counts_what_was_found_and_what_was_not(store: RunStore) -> None:
    clock = Clock()
    run = await store.create(lyrics("a", "b"))
    await runner(store, clock, Services(clock, b=[False])).run(run)
    done = await progress(store)
    assert (done.state, done.queued, done.found, done.not_found, done.failed, done.remaining) == ("done", 2, 1, 1, 0, 0)


@pytest.mark.asyncio
async def test_a_failed_lookup_is_retried_later_and_never_counted_as_not_found(store: RunStore) -> None:
    clock = Clock()
    services = Services(clock, a=[LookupFailedError(), True])
    await runner(store, clock, services).run(await store.create(lyrics("a")))
    first, second = (when for _, when in services.asked)
    assert second - first >= timedelta(seconds=60)
    done = await progress(store)
    assert (done.found, done.not_found, done.failed) == (1, 0, 0)


@pytest.mark.asyncio
async def test_a_lookup_that_keeps_failing_backs_off_and_ends_as_failed(store: RunStore) -> None:
    clock = Clock()
    services = Services(clock, a=[LookupFailedError()])
    await runner(store, clock, services).run(await store.create(lyrics("a")))
    waits = [(b - a).total_seconds() for (_, a), (_, b) in zip(services.asked, services.asked[1:], strict=False)]
    assert len(services.asked) == MAX_ATTEMPTS
    assert waits == sorted(waits)
    assert waits[-1] > waits[0]
    done = await progress(store)
    assert (done.state, done.failed, done.not_found) == ("done", 1, 0)


@pytest.mark.asyncio
async def test_a_throttling_service_holds_all_its_lookups_but_not_the_others(store: RunStore) -> None:
    clock = Clock()
    services = Services(clock, a=[LookupFailedError(throttled=True), True])
    run = await store.create([*lyrics("a", "b"), Lookup("file", "c", "cover")])
    await runner(store, clock, services).run(run)
    asked = dict(services.asked)
    assert asked["c"] == START
    assert asked["b"] - START >= timedelta(seconds=60)


@pytest.mark.asyncio
async def test_over_a_hundred_lookups_run_in_batches_with_a_pause_between_them(store: RunStore) -> None:
    clock = Clock()
    services = Services(clock)
    await runner(store, clock, services).run(await store.create(lyrics(*map(str, range(BATCH_OVER + 20)))))
    assert clock.slept == [60.0, 60.0]  # after 50 and after 100, none after the last
    assert [when for _, when in services.asked].count(START) == 50


@pytest.mark.asyncio
async def test_a_hundred_lookups_or_fewer_run_without_a_pause(store: RunStore) -> None:
    clock = Clock()
    await runner(store, clock, Services(clock)).run(await store.create(lyrics(*map(str, range(BATCH_OVER)))))
    assert clock.slept == []


@pytest.mark.asyncio
async def test_cancelling_stops_the_run_and_resuming_does_the_rest(store: RunStore) -> None:
    clock = Clock()
    run = await store.create(lyrics("a", "b", "c"))
    services = Services(clock)

    async def cancel_after_one(lookup: Lookup) -> bool:
        assert await store.cancel(run)
        return await services(lookup)

    await Runner(store, cancel_after_one, batch_size=50, pause=60.0, clock=clock, sleep=clock.sleep).run(run)
    stopped = await progress(store)
    assert (stopped.state, stopped.found, stopped.remaining) == ("cancelled", 1, 2)
    assert await store.resume(run)
    await runner(store, clock, services).run(run)
    done = await progress(store)
    assert (done.state, done.found, done.remaining) == ("done", 3, 0)
    assert [target for target, _ in services.asked] == ["a", "b", "c"]


@pytest.mark.asyncio
async def test_resuming_a_finished_run_tries_the_failed_ones_again(store: RunStore) -> None:
    clock = Clock()
    run = await store.create(lyrics("a"))
    services = Services(clock, a=[*[LookupFailedError() for _ in range(MAX_ATTEMPTS)], True])
    await runner(store, clock, services).run(run)
    assert await store.resume(run)
    await runner(store, clock, services).run(run)
    done = await progress(store)
    assert (done.found, done.failed) == (1, 0)
    assert not await store.resume(run)  # nothing is left


@pytest.mark.asyncio
async def test_a_run_survives_a_restart(store: RunStore, database_url: str) -> None:
    clock = Clock()
    await store.create(lyrics("a", "b"))
    engine = make_engine(database_url)
    try:
        after = RunStore(make_sessions(engine))
        run = await after.active()
        assert run is not None
        await runner(after, clock, Services(clock)).run(run)
    finally:
        await engine.dispose()
    assert (await progress(store)).state == "done"


@pytest.mark.asyncio
async def test_only_one_run_at_a_time(store: RunStore) -> None:
    await store.create(lyrics("a"))
    with pytest.raises(RunInProgressError):
        await store.create(lyrics("b"))


@pytest.mark.asyncio
async def test_an_unexpected_error_fails_one_lookup_and_the_run_goes_on(store: RunStore) -> None:
    clock = Clock()
    services = Services(clock, a=[RuntimeError("boom")])
    await runner(store, clock, services).run(await store.create(lyrics("a", "b")))
    done = await progress(store)
    assert (done.state, done.failed, done.found) == ("done", 1, 1)


@pytest.mark.asyncio
async def test_an_unexpected_error_is_logged_without_its_message(store: RunStore, caplog: pytest.LogCaptureFixture) -> None:
    clock = Clock()
    services = Services(clock, a=[RuntimeError("cannot read Paper Lanterns.wav")])
    await runner(store, clock, services).run(await store.create(lyrics("a")))
    assert "lyrics lookup failed" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "Lanterns" not in caplog.text


def test_the_models_declare_the_indexes_the_migration_makes() -> None:
    declared = {
        index.name: index.unique for row in (RunRow, ItemRow) for index in row.metadata.tables[row.__tablename__].indexes
    }

    assert declared == {"uq_find_missing_running": True, "ix_find_missing_items_run": False}
