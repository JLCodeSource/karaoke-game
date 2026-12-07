from collections.abc import AsyncIterator

import pytest
from fake_api import FakeApi, FastMCPClient, connect


@pytest.fixture
def api() -> FakeApi:
    return FakeApi()


@pytest.fixture
async def mcp(api: FakeApi) -> AsyncIterator[FastMCPClient]:
    async with connect(api) as client:
        yield client
