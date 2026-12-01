"""The shared sliding-window limiter, on a fake clock."""

import pytest

from rate_limit import SlidingWindow


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def window(clock: FakeClock) -> SlidingWindow:
    return SlidingWindow(clock)


def test_hits_up_to_the_limit_pass(window: SlidingWindow) -> None:
    assert [window.hit("a", 3, 60) for _ in range(3)] == [None, None, None]


def test_one_over_the_limit_says_how_long_to_wait(window: SlidingWindow, clock: FakeClock) -> None:
    for _ in range(3):
        window.hit("a", 3, 60)
        clock.now += 10  # hits at 0, 10 and 20 seconds
    assert window.hit("a", 3, 60) == 30  # the first hit leaves the window at 60; it is 30 now


def test_the_wait_rounds_up_and_is_at_least_a_second(window: SlidingWindow, clock: FakeClock) -> None:
    window.hit("a", 1, 60)
    clock.now += 59.2
    assert window.hit("a", 1, 60) == 1
    clock.now = 1000.0 + 59.999
    assert window.hit("a", 1, 60) == 1


def test_a_refused_hit_does_not_extend_the_wait(window: SlidingWindow, clock: FakeClock) -> None:
    window.hit("a", 1, 60)
    clock.now += 30
    assert window.hit("a", 1, 60) == 30
    clock.now += 30  # the first hit is now out of the window
    assert window.hit("a", 1, 60) is None


def test_hits_pass_again_once_they_leave_the_window(window: SlidingWindow, clock: FakeClock) -> None:
    for _ in range(3):
        window.hit("a", 3, 60)
    clock.now += 60
    assert window.hit("a", 3, 60) is None


def test_keys_are_limited_separately(window: SlidingWindow) -> None:
    window.hit("a", 1, 60)
    assert window.hit("a", 1, 60) is not None
    assert window.hit("b", 1, 60) is None


def test_a_limit_below_one_refuses_everything(window: SlidingWindow) -> None:
    assert window.hit("a", 0, 60) is not None


def test_idle_keys_are_forgotten(window: SlidingWindow, clock: FakeClock) -> None:
    for number in range(50):
        window.hit(f"client-{number}", 5, 60)
    clock.now += 61
    window.hit("fresh", 5, 60)
    assert window.tracked() == 1
