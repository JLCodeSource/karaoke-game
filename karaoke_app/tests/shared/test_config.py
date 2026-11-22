import re

from shared import config


def names(prefix_or_suffix: str) -> dict[str, str]:
    return {k: v for k, v in vars(config).items() if k.endswith(prefix_or_suffix) and isinstance(v, str)}


def test_buckets_and_topics_are_valid_names() -> None:
    for value in [*names("_BUCKET").values(), *names("_TOPIC").values()]:
        assert re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", value), value  # valid as an S3 bucket and a Kafka topic


def test_bucket_names_are_distinct_and_namespaced() -> None:
    buckets = list(names("_BUCKET").values())
    assert len(buckets) == len(set(buckets)) == 6
    assert all(bucket.startswith("karaoke-") for bucket in buckets)


def test_topic_names_are_distinct() -> None:
    topics = list(names("_TOPIC").values())
    assert len(topics) == len(set(topics)) == 4


def test_audio_object_suffixes() -> None:
    assert config.VOCALS_SUFFIX == "_vocals.mp3"
    assert config.ACCOMPANIMENT_SUFFIX == "_accompaniment.mp3"
