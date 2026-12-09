"""The music mount: one host root, read-only, at a fixed container path (docs/storage.md)."""

from tests.compose_support import base_resolved, environ_without, service_environment, stack_environment

MUSIC_SETTINGS = ("MUSIC_DIR", "MUSIC_HOST_ROOT", "KARAOKE_DATA_DIR")


def music_mounts(**env: str) -> list[dict[str, object]]:
    """The karaoke-app's bind mounts that end up at /music, under an environment with no music settings but ENV."""
    clean = environ_without(*MUSIC_SETTINGS) | stack_environment(**env)
    services = base_resolved(clean)["services"]
    volumes = services["karaoke-app"]["volumes"]  # type: ignore[index]
    assert isinstance(volumes, list)
    return [v for v in volumes if v["target"] == "/music"]


def test_the_default_is_the_music_folder_in_the_home_folder_mounted_read_only() -> None:
    """No setting needed: the folder most people already keep their music in."""
    [mount] = music_mounts(HOME="/home/someone")
    assert mount["read_only"] is True
    assert mount["source"] == "/home/someone/Music"


def test_an_existing_music_dir_still_decides_what_is_mounted() -> None:
    [mount] = music_mounts(MUSIC_DIR="/srv/songs")
    assert (mount["source"], mount["read_only"]) == ("/srv/songs", True)


def test_a_host_root_wins_over_music_dir_and_is_still_read_only() -> None:
    [mount] = music_mounts(MUSIC_DIR="/srv/songs", MUSIC_HOST_ROOT="/home/someone")
    assert (mount["source"], mount["target"], mount["read_only"]) == ("/home/someone", "/music", True)


def test_the_app_always_sees_the_root_at_the_same_path() -> None:
    env = service_environment("karaoke-app", MUSIC_HOST_ROOT="/home/someone")
    assert env["MUSIC_ROOT"] == "/music"


def test_no_folder_is_scanned_before_the_host_picks_one() -> None:
    """The default mount, a chosen root and the older MUSIC_DIR alike: the host picks folders in the app."""
    assert service_environment("karaoke-app")["MUSIC_AUTO_ADD"] == "0"
    assert service_environment("karaoke-app", MUSIC_HOST_ROOT="/home/someone")["MUSIC_AUTO_ADD"] == "0"
    assert service_environment("karaoke-app", MUSIC_DIR="/srv/songs")["MUSIC_AUTO_ADD"] == "0"
