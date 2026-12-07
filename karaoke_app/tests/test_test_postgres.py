"""The test Postgres keeps its data in memory: no volume is mounted, so removing it leaves nothing on the disk.

The image declares a VOLUME for its data, which docker fills with an anonymous volume unless something else is mounted
there; one was left behind per run (shared/testing/servers.py removes the container).
"""

from sqlalchemy.engine import make_url

from shared.testing import servers


def test_the_test_postgres_mounts_no_volume(postgres_admin_url: str) -> None:
    port = make_url(postgres_admin_url).port
    assert port is not None
    assert servers.volumes_of_server(port) == []
