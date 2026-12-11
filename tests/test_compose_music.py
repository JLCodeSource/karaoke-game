"""The music mount: one host root at a fixed container path, read-only only if asked (docs/storage.md)."""

import os
import subprocess
from pathlib import Path

import yaml

from tests.compose_support import ROOT, base_resolved, environ_without, service_environment, stack_environment

MUSIC_SETTINGS = ("MUSIC_DIR", "MUSIC_HOST_ROOT", "KARAOKE_DATA_DIR")


def environ_without_music() -> dict[str, str]:
    """This environment with no music settings."""
    return environ_without(*MUSIC_SETTINGS)


def music_mounts(**env: str) -> list[dict[str, object]]:
    """The karaoke-app's bind mounts that end up at /music, under an environment with no music settings but ENV."""
    clean = environ_without_music() | stack_environment(**env)
    services = base_resolved(clean)["services"]
    volumes = services["karaoke-app"]["volumes"]  # type: ignore[index]
    assert isinstance(volumes, list)
    return [v for v in volumes if v["target"] == "/music"]


def test_the_default_is_the_music_folder_in_the_home_folder_mounted_read_write() -> None:
    """No setting needed: the folder most people already keep their music in."""
    [mount] = music_mounts(HOME="/home/someone")
    assert not mount.get("read_only")
    assert mount["source"] == "/home/someone/Music"


def test_an_existing_music_dir_still_decides_what_is_mounted() -> None:
    [mount] = music_mounts(MUSIC_DIR="/srv/songs")
    assert (mount["source"], mount.get("read_only", False)) == ("/srv/songs", False)


def test_a_host_root_wins_over_music_dir() -> None:
    [mount] = music_mounts(MUSIC_DIR="/srv/songs", MUSIC_HOST_ROOT="/home/someone")
    assert (mount["source"], mount["target"]) == ("/home/someone", "/music")


def test_the_app_always_sees_the_root_at_the_same_path() -> None:
    env = service_environment("karaoke-app", MUSIC_HOST_ROOT="/home/someone")
    assert env["MUSIC_ROOT"] == "/music"


def test_no_folder_is_scanned_before_the_host_picks_one() -> None:
    """The default mount, a chosen root and the older MUSIC_DIR alike: the host picks folders in the app."""
    assert service_environment("karaoke-app")["MUSIC_AUTO_ADD"] == "0"
    assert service_environment("karaoke-app", MUSIC_HOST_ROOT="/home/someone")["MUSIC_AUTO_ADD"] == "0"
    assert service_environment("karaoke-app", MUSIC_DIR="/srv/songs")["MUSIC_AUTO_ADD"] == "0"


def test_compose_creates_a_missing_music_folder_so_a_fresh_clone_starts() -> None:
    """A machine with no ~/Music must still come up with a bare `docker compose up` (make up creates it as you first).

    Read from the file itself: `compose config` shows or leaves out this setting depending on the compose version.
    """
    config: dict[str, dict[str, dict[str, object]]] = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    volumes = config["services"]["karaoke-app"]["volumes"]
    assert isinstance(volumes, list)
    [bind] = [v["bind"] for v in volumes if isinstance(v, dict) and v.get("target") == "/music"]
    assert bind == {"create_host_path": True}


def run_make_up(tmp_path: Path, **env: str) -> list[str]:
    """`make up` with a fake docker that records its arguments; returns them. HOME is a private folder."""
    home = tmp_path / "home"
    home.mkdir()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker = fake_bin / "docker"
    docker.write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/docker-calls"\n')
    docker.chmod(0o755)
    clean = environ_without_music()
    run_env = clean | {"HOME": str(home), "PATH": f"{fake_bin}:{clean['PATH']}"} | env
    subprocess.run(["make", "-C", str(ROOT), "up"], env=run_env, check=True, capture_output=True)  # noqa: S603, S607
    return (tmp_path / "docker-calls").read_text().splitlines()


def test_make_up_creates_the_default_music_folder_as_the_invoking_user(tmp_path: Path) -> None:
    calls = run_make_up(tmp_path)
    music = tmp_path / "home" / "Music"
    assert music.is_dir()
    assert music.stat().st_uid == os.getuid()
    assert calls == ["compose up -d"]


def test_make_up_leaves_the_home_folder_alone_when_music_is_set_elsewhere(tmp_path: Path) -> None:
    run_make_up(tmp_path, MUSIC_HOST_ROOT=str(tmp_path / "songs"))
    assert not (tmp_path / "home" / "Music").exists()


def test_music_read_only_true_forces_a_read_only_mount_and_tells_the_app() -> None:
    """The mount and the app have to agree: the app never offers a rename it cannot do."""
    [mount] = music_mounts(MUSIC_READ_ONLY="true")
    assert mount["read_only"] is True
    assert service_environment("karaoke-app", MUSIC_READ_ONLY="true")["MUSIC_READ_ONLY"] == "true"


def test_unset_the_app_is_told_nothing_so_the_admin_switch_decides() -> None:
    assert service_environment("karaoke-app")["MUSIC_READ_ONLY"] == ""
