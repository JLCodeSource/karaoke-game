"""The e2e compose stack binds no host folder: docker creates a missing one as root, which blocks `git worktree remove`."""

from tests.compose_support import ROOT, e2e_config, environ_without

HOST_FOLDER_SETTINGS = ("MUSIC_DIR", "KARAOKE_DATA_DIR", "MINIO_DATA_DIR", "POSTGRES_DATA_DIR")


def test_the_e2e_stack_bind_mounts_no_data_folder_from_the_worktree() -> None:
    """With nothing set, the base file would mount ./data/music, and docker would create it as root."""
    mounts = [
        (name, volume["source"])
        for name, service in e2e_config(environ_without(*HOST_FOLDER_SETTINGS)).items()
        for volume in service.get("volumes", [])
        if volume["type"] == "bind" and volume["source"].startswith(str(ROOT / "data"))
    ]
    assert mounts == []


AIO_CAP = "--max-networking-io-control-blocks=1000"


def test_the_e2e_redpanda_reserves_few_kernel_aio_slots() -> None:
    """Each Redpanda reserves ~11,000 of the kernel's 65,536 async I/O slots (fs.aio-max-nr), and the live stack, every
    run's test servers and the e2e stack all hold one: with the limit used up the next one dies at startup with "Could
    not setup Async I/O" and the e2e tests find nothing on the Kafka port. The flag brings one down to ~2,000."""
    command = " ".join(str(c) for c in e2e_config(environ_without("HOST_PORT_"))["redpanda"]["command"])
    assert AIO_CAP in command


def test_the_throwaway_test_servers_redpanda_reserves_few_kernel_aio_slots() -> None:
    script = (ROOT / "scripts" / "test-changed.sh").read_text()
    start = next(line for line in script.splitlines() if "redpanda start" in line)
    assert AIO_CAP in start
