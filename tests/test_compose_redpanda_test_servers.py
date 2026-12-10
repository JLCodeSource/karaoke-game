"""scripts/test-changed.sh starts its test Redpanda and e2e stack as the game runs: TLS and a login on every API."""

import itertools
import json
import re
import subprocess
import sys

from shared.testing.redpanda_options import broker_options, container_options
from tests.compose_support import ROOT
from tests.test_compose_ports import e2e_step

SCRIPT = ROOT / "scripts" / "test-changed.sh"
ARGS_SCRIPT = ROOT / "scripts" / "redpanda_test_args.py"


def servers_function() -> str:
    text = SCRIPT.read_text()
    return text[text.index("servers() {") : text.index("compose_name() {")]


def make_tls_dir_function() -> str:
    text = SCRIPT.read_text()
    start = text.index("make_tls_dir() {")
    return text[start : text.index("\n}\n", start)]


def test_the_args_script_prints_the_options_the_python_test_servers_use() -> None:
    """One definition (shared/testing/servers.py): the shell script asks for it instead of keeping a copy that drifts."""
    done = subprocess.run(  # noqa: S603
        [sys.executable, str(ARGS_SCRIPT), "1001", "1002", "1003", "me", "pw"], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == broker_options(1001, 1002, 1003, "me", "pw")


def test_the_throwaway_test_servers_get_a_certificate_and_start_the_broker_with_the_shared_options() -> None:
    servers = servers_function()
    assert "make_tls_dir tls_dir" in servers
    assert "ops/redpanda-tls.sh" in make_tls_dir_function()
    assert "redpanda_test_args.py" in servers
    assert '-v "$tls_dir:/tls:ro"' in servers
    assert "--set redpanda.enable_sasl=true" not in servers  # the options come from the shared definition, not a copy


def test_the_throwaway_test_servers_tell_the_suites_about_the_ca_and_the_http_apis() -> None:
    servers = servers_function()
    for name in ("TEST_REDPANDA_TLS_CA", "TEST_REDPANDA_PROXY_URL", "TEST_REDPANDA_ADMIN_URL"):
        assert name in servers


def test_the_throwaway_test_servers_wait_for_the_registry_with_its_login_over_https() -> None:
    servers = servers_function()
    wait = next(line for line in servers.splitlines() if 'wait_for "the schema registry"' in line)
    assert "-u " in wait
    assert "--cacert" in wait
    assert "https://127.0.0.1:$registry_port" in servers
    assert "http://127.0.0.1:$registry_port" not in servers
    for name in ("TEST_REDPANDA_PROXY_URL", "TEST_REDPANDA_ADMIN_URL", "TEST_SCHEMA_REGISTRY_URL"):
        assert re.search(rf"{name}=https://127\.0\.0\.1:", servers)


def test_every_http_api_of_a_test_broker_is_tls() -> None:
    options = broker_options(1001, 1002, 1003, "me", "pw")
    settings = dict(item.split("=", 1) for flag, item in itertools.pairwise(options) if flag == "--set")
    for key in ("schema_registry.schema_registry_api_tls", "pandaproxy.pandaproxy_api_tls"):
        (entry,) = json.loads(settings[key])
        assert (entry["name"], entry["enabled"]) == ("main", True)
        assert (entry["cert_file"], entry["key_file"]) == ("/tls/broker.pem", "/tls/broker.key")
    (admin,) = json.loads(settings["redpanda.admin_api_tls"])  # the admin API's listener has no name
    assert admin["enabled"] is True
    assert "name" not in admin


def test_the_scripts_ask_rpk_for_the_cluster_health_over_tls() -> None:
    """The admin API is TLS now: rpk inside the container needs the CA (the folder is mounted at /tls)."""
    script = SCRIPT.read_text()
    for line in (line for line in script.splitlines() if "rpk cluster health" in line):
        assert "-X admin.tls.enabled=true" in line
        assert "-X admin.tls.ca=/tls/ca.pem" in line


def test_the_e2e_step_makes_a_certificate_folder_before_it_starts_the_stack() -> None:
    step = e2e_step()
    assert "make_tls_dir e2e_tls" in step
    assert step.index("make_tls_dir e2e_tls") < step.index('"${COMPOSE[@]}" up')
    assert "export REDPANDA_TLS_DIR=" in step
    assert "REDPANDA_TLS_CA=" in step  # the tests and the readiness probe trust it


def test_the_e2e_tests_connect_over_tls() -> None:
    text = (ROOT / "tests" / "e2e" / "test_pipeline.py").read_text()
    assert '"SASL_SSL"' in text
    assert "REDPANDA_TLS_CA" in text
    assert "SASL_PLAINTEXT" not in text


def test_a_test_broker_takes_a_fixed_small_share_of_memory() -> None:
    """In dev-container mode an idle test Redpanda took about 3.6 GiB (it sizes itself from the host's RAM); with
    --memory=512M and nothing reserved for the OS it idles near 100 MiB, and still starts, produces and consumes."""
    options = broker_options(1001, 1002, 1003, "me", "pw")
    assert "--memory=512M" in options
    assert "--reserve-memory=0M" in options


def test_a_test_brokers_container_is_capped_with_room_above_redpanda_itself() -> None:
    """Redpanda's own --memory bounds its allocator; docker's cap bounds the rest (the process, rpk, its tmpfs data), so
    a broker that grew anyway is killed alone instead of the run's tests."""
    assert container_options() == ["--memory=1g"]


def test_the_args_script_prints_the_container_options_when_asked() -> None:
    done = subprocess.run(  # noqa: S603
        [sys.executable, str(ARGS_SCRIPT), "--container"], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == container_options()


def test_the_throwaway_test_broker_is_started_with_the_container_options() -> None:
    servers = servers_function()
    assert "redpanda_test_args.py --container" in servers
    assert servers.index('"${container_args[@]}"') < servers.index('"$REDPANDA_IMAGE" redpanda start')
