"""The real test Redpanda runs under a memory cap: left to itself, in dev-container mode, it took about 3.6 GiB idle."""

from shared.testing import servers


def test_the_test_redpanda_runs_under_a_one_gibibyte_cap(redpanda: str) -> None:
    port = int(redpanda.split(",")[0].rsplit(":", 1)[1])
    assert servers.memory_limit_of_server(port) == 1024**3
