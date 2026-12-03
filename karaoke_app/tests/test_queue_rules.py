"""The queue's pure rules: tidy singer names, and where a turn goes with fair rotation."""

import hmac

import pytest

from queue_rules import MAX_SINGERS, clean_singers, fair_index, rounds, same_owner

A, B, C = ["Ann"], ["Bob"], ["Cat"]


def test_singers_are_trimmed_deduplicated_and_limited() -> None:
    assert clean_singers(["  Ann ", "ann", "", "Bob"]) == ["Ann", "Bob"]
    assert clean_singers([f"S{i}" for i in range(10)]) == [f"S{i}" for i in range(MAX_SINGERS)]
    assert clean_singers(["x" * 100]) == ["x" * 24]
    assert clean_singers([]) == []


def test_rounds_count_each_singers_earlier_turns() -> None:
    assert rounds([A, A, B, A, B]) == [0, 1, 0, 2, 1]


def test_a_duet_is_in_the_round_of_its_busiest_singer() -> None:
    assert rounds([A, ["Ann", "Bob"], B]) == [0, 1, 1]  # Bob's solo is his second turn


def test_open_turns_take_turns_among_themselves() -> None:
    assert rounds([[], [], A]) == [0, 1, 0]


@pytest.mark.parametrize(
    ("waiting", "new", "expected"),
    [
        ([], A, 0),
        ([A, A], B, 1),  # Bob's first turn goes before Ann's second
        ([A, A, A], B, 1),
        ([A, B, A], B, 3),  # Bob's second turn goes after Ann's second
        ([A, B], C, 2),  # everyone has had one: to the end
        ([A, A, B], ["Bob", "Cat"], 3),  # Bob already has a first-round turn
        ([A, A], [], 1),  # an open turn counts as its own singer
    ],
)
def test_fair_index(waiting: list[list[str]], new: list[str], expected: int) -> None:
    assert fair_index(waiting, new) == expected


def test_a_turns_owner_is_compared_in_constant_time(monkeypatch: pytest.MonkeyPatch) -> None:
    compared: list[tuple[bytes, bytes]] = []
    real = hmac.compare_digest

    def spy(a: bytes, b: bytes) -> bool:
        compared.append((a, b))
        return real(a, b)

    monkeypatch.setattr(hmac, "compare_digest", spy)
    assert same_owner("guest:abc", "guest:abc")
    assert not same_owner("guest:abc", "guest:abd")
    assert not same_owner(None, "guest:abc")  # a turn from before owners: nobody's
    assert not same_owner("guest:abc", None)
    assert compared == [(b"guest:abc", b"guest:abc"), (b"guest:abc", b"guest:abd")]
