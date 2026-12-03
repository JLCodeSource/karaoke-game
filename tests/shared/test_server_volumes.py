"""The real test servers keep their data in memory: no volume is mounted, so removing them leaves nothing on the disk.

Each image declares a VOLUME for its data, which docker fills with an anonymous volume unless something else is mounted
there; ``docker rm -f`` without ``-v`` then left one behind per server, hundreds a day.
"""

from shared.testing import servers


def test_the_test_minio_mounts_no_volume(minio: servers.MinioServer) -> None:
    port = int(minio.endpoint.rsplit(":", 1)[1])
    assert servers.volumes_of_server(port) == []


def test_the_test_redpanda_mounts_no_volume(redpanda: str) -> None:
    port = int(redpanda.split(",")[0].rsplit(":", 1)[1])
    assert servers.volumes_of_server(port) == []
